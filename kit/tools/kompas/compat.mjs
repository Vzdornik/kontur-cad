// Fail closed. Each supported release has a fixed schema inventory and contract.
const profiles = new Map([
  ['0.21.1', {operations:144, contract:'1.0'}],
  ['0.24.0', {operations:149, contract:'1.0'}],
  ['0.25.0', {operations:150, contract:'1.0'}],
])
export const supported = version => profiles.has(version)
export const compatible = response => {
  const profile = profiles.get(response?.result?.server_version)
  return !!profile && response.contract_version === profile.contract
}
export const operationCount = version => profiles.get(version)?.operations
export const versionError = 'Нужен KompasMCP 0.21.1, 0.24.0 или 0.25.0 с контрактом 1.0'
