"""Run from an extracted patch folder: py apply_patch.py C:\photo-organizer"""
from pathlib import Path
import re,shutil,sys
root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
patch=Path(__file__).resolve().parent
main=root/'backend/main.py';ui=root/'frontend/src/main.tsx'
if not main.is_file() or not ui.is_file():raise SystemExit('Could not find backend/main.py and frontend/src/main.tsx. Pass your repository root path.')
for target in (main,ui):shutil.copy2(target,target.with_suffix(target.suffix+'.before-debug-fix.bak'))
shutil.copy2(patch/'backend/diagnostics.py',root/'backend/diagnostics.py')
shutil.copy2(patch/'frontend/src/diagnostics.tsx',root/'frontend/src/diagnostics.tsx')
s=main.read_text(encoding='utf-8')
if 'diagnostics.install(app)' not in s:
    s+='\nfrom . import diagnostics\ndiagnostics.install(app)\n'
main.write_text(s,encoding='utf-8')
s=ui.read_text(encoding='utf-8')
if "from './diagnostics'" not in s:
    s="import {safeApi,ErrorPanel} from './diagnostics';\n"+s
# Replace only the original compact api function, leaving all existing feature handlers intact.
start=s.find('async function api<T>')
end=s.find('\nfunction ',start)
if start<0 or end<0:raise SystemExit('Frontend API function shape differs. Backups created; edit main.tsx manually using diagnostics.tsx safeApi.')
original=s[start:end]
# The old function is one line, and may be followed by const fmt or function Thumb.
line_end=s.find('\n',start)
if line_end<0:raise SystemExit('Could not identify API function end')
old=s[start:line_end]
if 'fetch(' not in old:raise SystemExit('Unexpected API function; manual patch required')
s=s[:start]+"async function api<T>(url:string,body?:object):Promise<T>{return safeApi<T>(url,body)}"+s[line_end:]
# Place diagnostic panel at start of app's root main (not in every nested section).
pos=s.find('return <main>')
if pos<0:raise SystemExit('Could not locate root main element; manual patch required')
s=s[:pos]+s[pos:].replace('return <main>','return <main><ErrorPanel/>',1)
ui.write_text(s,encoding='utf-8')
print('Patched:',main,ui)
print('Backups: *.before-debug-fix.bak')
print('Next: cd frontend && npm run build; then restart start-windows.bat')
