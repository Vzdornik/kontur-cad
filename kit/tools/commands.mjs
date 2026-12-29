import {spawnSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'

export const tools = Object.freeze({
  slicer: 'Посмотреть слои OrcaSlicer и Bambu Studio, G-код Klipper и состав 3MF',
  accept: 'Выполнить план приёмки изделия и собрать общий отчёт',
  capture: 'Предложить требования по эталонной сборке STEP',
  components: 'Выбрать компоненты и построить проверяемый узел STEP',
  requirements: 'Проверить требования к изделию и показать изменения в 3D',
  viewer: 'Открыть сборку STEP, движение, сечения и сравнение в браузере',
  product: 'Сопоставить сборочный STEP, STL и столы 3MF',
  stepdiff: 'Сравнить две редакции STEP',
  inspector: 'Сверить STEP с заданием JSON',
  tolerance: 'Проверить сочетания отклонений и запас зазора',
  toolpath: 'Проверить сечения дорожек, мосты и опоры по G-коду',
  motion: 'Проверить движение, столкновения и зазор',
  handoff: 'Сверить плоскую сборку ZIP с независимым планом',
  printcheck: 'Сопоставить STEP и STL перед печатью',
  insert_joint: 'Рассчитать и проверить узел крышки с четырьмя вставками',
  sheet: 'Состав сборки, изготовление, печать, закупка или проверка листа',
  reverse: 'Совместить и сравнить STL с моделью STEP по точкам'
})

/** Run one local check in the pinned interpreter. Findings are data, not JS errors. */
export function runTool(name, args, {cwd=process.cwd(), timeout=600000}={}) {
  if (!Object.hasOwn(tools,name) || typeof name !== 'string')
    throw new TypeError('Unknown Kontur tool')
  if (!Array.isArray(args) || args.some(a=>typeof a !== 'string'))
    throw new TypeError('Expected an array of strings')
  const python = fileURLToPath(new URL('../.venv/Scripts/python.exe',import.meta.url))
  const script = fileURLToPath(new URL(name+'.py',import.meta.url))
  const p = spawnSync(python,['-I','-B','-X','utf8',script,...args],
    {cwd,timeout,windowsHide:true,encoding:'utf8',maxBuffer:4*1024*1024})
  if (p.error) throw p.error
  if (p.status===0 && args.some(a=>['-h','--help'].includes(a)) && p.stdout.startsWith('usage:'))
    return {code:0,help:p.stdout}
  let result
  try { result=JSON.parse(p.stdout) }
  catch { throw new Error((p.stderr || p.stdout || 'No tool output').trim().slice(-1600)) }
  if (![0,1,2,3].includes(p.status) || result.code!==p.status ||
      result.decision!==['pass','finding','unverified','error'][p.status])
    throw new Error('Invalid result from '+name)
  return result
}
