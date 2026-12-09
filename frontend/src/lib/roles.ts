import type { Role } from "../api/types";

const RANK: Record<Role, number> = { viewer: 0, member: 1, admin: 2, owner: 3 };

/** True when `role` is at least `minimum`. Used to hide buttons the server would refuse anyway (the server still decides). */
export function can(role: Role | undefined | null, minimum: Role): boolean {
  return role ? RANK[role] >= RANK[minimum] : false;
}
