import {session} from './session.mjs'

import {guard} from './response.mjs'
export {guard}

export function filtered(invoke,app) {
  const c=session(async(name,args)=>{
    try {
      const raw=await invoke(name,args)
      guard(raw,name==='kompas_run'?args.id:name,name==='kompas_run'?args.args:args)
      return raw
    } catch(e) { c.state.rev=null; throw e }
  },app)
  return c
}
