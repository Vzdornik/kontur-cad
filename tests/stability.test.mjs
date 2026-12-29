import test from 'node:test'
import {execFileSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
const file=s=>fileURLToPath(new URL(s,import.meta.url))
const python=file('../kit/.venv/Scripts/python.exe')
for (const [label,name] of [
 ['D01–D08 and R01, references, counterexamples and controls','stability_test.py'],
 ['boundary values, modal recovery, archives, geometry and plate links','limits_test.py']
]) test('stability | '+label,()=>{
 execFileSync(python,['-I','-B','-X','utf8',file('./'+name)],{windowsHide:true})
})
