import test from 'node:test'
import {execFileSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'

test('contracts | JSON, three reference frames and three mesh paths',()=>{
  const local=file=>fileURLToPath(new URL(file,import.meta.url))
  execFileSync(local('../kit/.venv/Scripts/python.exe'),
    ['-I','-B','-X','utf8',local('contracts_test.py')],{windowsHide:true})
})
