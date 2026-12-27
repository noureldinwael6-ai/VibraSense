import asyncio,os,json,pathlib,sys
from playwright.async_api import async_playwright
BASE='http://127.0.0.1:8787'
ROOT=pathlib.Path(__file__).resolve().parents[1]
async def main():
 errors=[]; screens=[]
 async with async_playwright() as p:
  browser=await p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
  page=await browser.new_page(viewport={'width':1366,'height':768},device_scale_factor=1)
  page.on('pageerror',lambda err:errors.append('JS: '+str(err)))
  page.on('console',lambda msg:errors.append('console: '+msg.text) if msg.type=='error' else None)
  async def shot(name):
   await page.wait_for_timeout(400);await page.screenshot(path=str(ROOT/'docs'/'qa'/(name+'.png')),full_page=True);screens.append(name)
  await page.goto(BASE,wait_until='networkidle');await page.wait_for_selector('.hero');await shot('overview-1366')
  await page.locator('#device-button').click();await page.wait_for_selector('#connect-port');await page.locator('[data-act="demo-connect"]').click();await page.wait_for_timeout(600)
  assert 'DEMO' in await page.locator('#main-status').inner_text()
  await page.locator('[data-page="test"]').first.click();await page.wait_for_selector('#sample-name');await shot('test-input-1366')
  await page.locator('#sample-name').fill('Water fixture')
  await page.locator('#sample-density').fill('1000')
  await page.locator('[data-act="create-sample"]').click();await page.wait_for_selector('[data-act="set-equilibrium"]')
  await shot('test-equilibrium-1366')
  await page.locator('[data-act="set-equilibrium"]').click();await page.wait_for_selector('[data-act="save-stretch"]')
  await page.locator('[data-act="save-stretch"]').click();await page.wait_for_selector('[data-act="start-capture"]')
  await page.locator('[data-act="start-capture"]').click()
  await page.wait_for_selector('[data-act="next-release"]',timeout=30000)
  await shot('test-review-1366')
  assert 'Review' in await page.locator('#view').inner_text()
  await page.locator('[data-page="sensor"]').first.click();await page.wait_for_selector('#sensor-plot');await shot('sensor-1366')
  await page.locator('[data-page="library"]').first.click();await page.wait_for_selector('#library-search');await shot('library-1366')
  await page.locator('button[data-act="preview-dataset"]').first.click();await page.wait_for_selector('.modal');await page.locator('[data-act="close-modal"]').click()
  await page.locator('[data-page="simulation"]').first.click();await page.wait_for_selector('#sim-xplot');await page.wait_for_timeout(1200);await shot('simulation-1366')
  await page.locator('[data-act="sim-run"]').click();await page.wait_for_timeout(1500);assert await page.locator('#sim-motion').count()==1
  await page.locator('[data-page="advanced"]').first.click();await shot('settings-1366')
  await page.locator('[data-page="history"]').first.click();await shot('history-1366')
  await page.set_viewport_size({'width':1920,'height':1080});await page.locator('[data-page="home"]').first.click();await shot('overview-1920')
  print(json.dumps({'screens':screens,'errors':errors},indent=2))
  await browser.close()
  assert not errors,errors
asyncio.run(main())
