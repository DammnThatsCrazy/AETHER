export {
  useCapabilities,
  hasCapability,
  hasAnyCapability,
  hasAllCapabilities,
  checkActionClass,
  checkDisclosureLevel,
} from './permissions';
export type {
  PermissionCheck,
  CapabilitySnapshot,
} from './permissions';
export { PermissionGate } from './permission-gate';
export type { PermissionGateProps } from './permission-gate';
