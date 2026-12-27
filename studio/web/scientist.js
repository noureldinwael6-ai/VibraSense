'use strict';
(() => {
 function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
 }

 function format(value) {
  if (Array.isArray(value)) {
   return value.map(format).join(Array.isArray(value[0]) ? ' or ' : ' – ');
  }
  return typeof value === 'number' ? String(Number(value.toPrecision(6))) : String(value);
 }

 function finding(card, source) {
  const box = node('div', undefined, 'vs-finding');
  box.append(node('strong', card.title), node('p', card.text));
  if (card.facts.length) {
   const facts = node('dl');
   for (const fact of card.facts) {
    facts.append(node('dt', fact.label), node('dd', format(fact.value) + ' ' + fact.unit));
   }
   box.append(facts);
  }
  for (const ref of card.sources || []) {
   const entry = node('details');
   entry.append(node('summary', ref.name + ' · ' + ref.section), node('blockquote', ref.excerpt),
                node('small', 'Source ' + ref.id + ' · SHA-256 ' + ref.sha256,'advanced-only'));
   box.append(entry);
  }
  box.append(node('small', source, 'advanced-only'));
  return box;
 }

 class Scientist extends HTMLElement {
  disconnectedCallback() {
   this.request?.abort();
  }

  attach(kind, id, chart) {
   this.innerHTML = '<div class="vs-top"><strong>Offline scientific assistant</strong>' +
     '<label><input type="checkbox"> Use local qwen3.5:0.8b for follow-up tools</label></div>' +
     '<div class="vs-prompts"></div><div class="vs-chat"></div>' +
     '<form><input maxlength="360" required aria-label="Question about this result" placeholder="Ask about this result or search the reports">' +
     '<button type="submit">Ask</button><button type="button" disabled>Stop</button></form>' +
     '<div class="vs-note" role="status">Offline rules are ready. Optional Ollama needs 2,048 MiB free and stops after 45 s.</div><div class="vs-links"></div>';
   this.kind = kind;
   this.resultId = id;
   this.log = this.querySelector('.vs-chat');
   this.status = this.querySelector('.vs-note');
   this.previous = '';
   this.stop = this.querySelector('form button[type=button]');
   this.stop.onclick = () => this.request?.abort();
   const input = this.querySelector('form input');
   this.querySelector('form').onsubmit = e => {
    e.preventDefault();
    const text = input.value.trim();
    if (text) this.ask(text);
    input.value = '';
   };
   const prompts = ['Explain my result', 'Compare mathematical models', 'How should I calibrate next?'];
   if (kind === 'analysis') {
    prompts.splice(1, 0, 'Why was trial rejected?');
    prompts.push('Refit field response');
   }
   for (const prompt of prompts) {
    const button = node('button', prompt);
    button.type = 'button';
    button.onclick = () => this.ask(prompt, prompt === 'Refit field response');
    this.querySelector('.vs-prompts').append(button);
   }
   const links = this.querySelector('.vs-links');
   if (chart) {
    const button = node('button', kind === 'analysis' ? 'Show raw XYZ' : 'Show response');
    button.type = 'button';
    button.onclick = () => document.querySelector(chart)?.scrollIntoView({block:'center'});
    links.append(button);
   }
   if (kind !== 'calibration') {
    const hub = node('a', 'Calibration hub');
    hub.href = '/web/hub.html';
    hub.target = '_blank';
    hub.rel = 'noopener';
    links.append(hub);
   }
   if (kind === 'analysis') {
    const evidence = node('button', 'Source JSON');
    evidence.type = 'button';
    evidence.onclick = () => this.parentElement.querySelector('a[href$="/json"]').click();
    links.append(evidence);
   }
  }

  async ask(question, refit=false, compact=false, previous=this.previous) {
   this.request?.abort();
   const controller = new AbortController();
   this.request = controller;
   this.stop.disabled = false;
   const local = this.querySelector('[type=checkbox]').checked;
   this.status.textContent = 'Checking the selected evidence…';
   const turn = node('article');
   turn.append(node('b', question, 'vs-question'));
   this.log.append(turn);
   if (this.log.childElementCount > 6) this.log.firstElementChild.remove();
   this.log.scrollTop = this.log.scrollHeight;
   const cards = new Map();
   let citation;
   const handle = event => {
    if (event.event === 'report') {
     if (event.id !== this.resultId || event.kind !== this.kind) throw Error('Result changed.');
     this.previous = question;
     citation = event.sha256.slice(0,12);
     turn.append(node('p', event.gate + ' · ' + event.origin, 'vs-decision'));
     for (const [tool, card] of Object.entries(event.cards)) {
      const item = finding(card, citation + ' · ' + tool.replaceAll('_', ' '));
      cards.set(tool, item);
      turn.append(item);
     }
     const record = node('details');
     record.className='advanced-only';
     record.append(node('summary', 'Evidence identifiers'));
     const ids = [event.id, event.sha256, event.setup, event.raw_sha256, ...event.references];
     record.append(node('small', ids.filter(Boolean).join(' · ')));
     turn.append(record);
     this.status.textContent = local ? 'Studio report ready. Waiting for local model…' : 'Studio report ready.';
     this.log.scrollTop = turn.offsetTop;
    } else if (event.event === 'selection') {
     if (!citation) throw Error('Missing result.');
     const selected = node('div', undefined, 'vs-selection');
     selected.append(node('strong', 'Focus selected by ' + event.model));
     for (const [tool, card] of Object.entries(event.cards)) {
      selected.append(cards.get(tool) || finding(card, citation + ' · ' + tool.replaceAll('_', ' ')));
     }
     turn.querySelector('.vs-decision').after(selected);
     this.status.textContent = 'Verified Studio evidence · local model ' + event.digest.slice(0,12);
    } else if (event.event === 'progress') {
     this.status.textContent = 'Studio report ready. Checking local tool selection…';
    } else if (event.event === 'fallback') {
     this.status.textContent = event.message;
     if (event.compact_retry && local && !compact) {
      const retry = node('button', 'Retry Qwen with less memory');
      retry.type = 'button';
      retry.onclick = () => {
       if (!this.querySelector('[type=checkbox]').checked) {
        this.status.textContent = 'Enable local Qwen to retry.';
        return;
       }
       this.ask(question, refit, true, previous);
      };
      this.status.append(' ', retry);
     }
    }
   };
   try {
    const response = await fetch('/api/scientist/ask', {
     method:'POST', headers:{'Content-Type':'application/json'}, signal:controller.signal,
     body:JSON.stringify({kind:this.kind, id:this.resultId, question, previous, local_model:local, compact_model:compact, refit})
    });
    if (!response.ok) {
     const detail = (await response.json()).detail;
     throw Error(typeof detail === 'string' ? detail : 'Unable to read this result.');
    }
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = '';
    for (;;) {
     const {done, value} = await reader.read();
     if (done || controller.signal.aborted) break;
     const lines = (pending + value).split('\n');
     pending = lines.pop();
     for (const line of lines) if (line) handle(JSON.parse(line));
    }
   } catch (err) {
    if (this.request === controller) {
     this.status.textContent = controller.signal.aborted ? 'Stopped.' : err.message;
    }
   } finally {
    if (this.request === controller) {
     this.stop.disabled = true;
     this.request = null;
    }
   }
  }
 }

 customElements.define('vs-scientist', Scientist);
 window.mountScientist = (container, kind, id, chart) => {
  container.querySelector('vs-scientist')?.remove();
  const panel = document.createElement('vs-scientist');
  panel.attach(kind, id, chart);
  if (kind === 'analysis') container.prepend(panel);
  else container.append(panel);
 };
})();
