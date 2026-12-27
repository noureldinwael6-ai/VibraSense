"""Read-only original workspace comparison. Run only on the development host."""
from pathlib import Path
import hashlib,json,subprocess
root=Path.cwd()
base=root.parent/'Full app 2/VibraSense_Studio_7_1_Enhanced_Verified/VibraSense_Studio_7_1'
old=root.parent/'Vibrasense full app'
def git(*a):
 return subprocess.check_output(['git','--no-optional-locks','-c','safe.directory='+old.as_posix(),*a],cwd=old).decode('utf8').strip().splitlines()
items=json.loads((root/'evidence/m0/studio_baseline.json').read_bytes())
for item in items:
 p=base/item['path']
 assert hashlib.sha256(p.read_bytes()).hexdigest()==item['sha256'],p
print('PASS original Studio SHA-256',len(items),'files')
head=git('rev-parse','HEAD')[0]
assert head==(root/'evidence/m0/legacy-head.txt').read_text(encoding='utf-8-sig').split()[0]
status=git('status','--short','--branch','--untracked-files=all')
assert status==(root/'evidence/m0/legacy-git-status.txt').read_text(encoding='utf-8-sig').strip().splitlines()
print('PASS legacy HEAD',head,'and',len(status),'status lines including branch. This checks paths, not untracked contents.')
assert not subprocess.check_output(['git','diff','m6-checkpoint','--name-only','--',*[f'evidence/m{i}' for i in range(7)]])
print('PASS no changes to M0 through M6 evidence since m6-checkpoint')
