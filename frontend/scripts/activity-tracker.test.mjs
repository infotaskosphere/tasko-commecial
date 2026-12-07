// Taskosphere → Activity Tracker: Team Activity + Reports on one page, same access as before
// (admins of a licensee workspace with the Taskosphere licence and either page permission).
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { canAccessPath, hasEffectivePermission } from "../src/lib/commercialPermissionMatrix.js";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "../src");
const src = (p) => fs.readFileSync(path.join(root, p), "utf8");
// A licensee admin's pages are the licence's selected pages (selected_features), per module.
const admin = (pages, modules = ["taskosphere"]) => ({
  id: "u1", role: "admin", company_id: "co-1", licensed_modules: modules,
  selected_features: Object.fromEntries(modules.map((m) => [m, ["can_view_dashboard", ...pages]])),
  permissions: Object.fromEntries(pages.map((p) => [p, true])),
});

const staff = (perms, modules = ["taskosphere"]) => ({
  id: "u2", role: "staff", company_id: "co-1", licensed_modules: modules,
  selected_features: Object.fromEntries(modules.map((m) => [m, ["can_view_tasks"]])),
  permissions: { can_access_taskosphere: true, can_view_tasks: true, ...perms },
});

test("comes with every Taskosphere licence for the admin, even when the licence lists no such page", () => {
  assert.equal(canAccessPath(admin([]), "/activity-tracker"), true);
  assert.equal(hasEffectivePermission(admin([]), "can_view_staff_activity"), true);
  assert.equal(hasEffectivePermission(admin([]), "can_view_reports"), true);
  assert.equal(hasEffectivePermission(admin([]), "can_view_audit_logs"), false); // still sold separately
  assert.equal(canAccessPath(admin([], ["compliance"]), "/activity-tracker"), false);
});

test("users open it only when their admin grants Team Activity or Reports", () => {
  assert.equal(canAccessPath(staff({}), "/activity-tracker"), false);
  assert.equal(canAccessPath(staff({ can_view_staff_activity: false, can_view_reports: false }), "/activity-tracker"), false);
  assert.equal(canAccessPath(staff({ can_view_reports: true }), "/activity-tracker"), true);
  assert.equal(canAccessPath(staff({ can_view_staff_activity: true }), "/activity-tracker"), true);
  assert.equal(canAccessPath(staff({ can_view_staff_activity: true }, ["finix"]), "/activity-tracker"), false);
});

test("the old pages redirect to the matching tab and the sidebar lists it under Taskosphere", () => {
  const routes = src("AppRoutes.jsx");
  assert.match(routes, /path="\/staff-activity" element={<Navigate to="\/activity-tracker\?tab=team" replace \/>}/);
  assert.match(routes, /path="\/reports" element={<Navigate to="\/activity-tracker\?tab=reports" replace \/>}/);
  assert.match(routes, /path="\/activity-tracker" element={<ActivityTrackerGate><ActivityTracker \/><\/ActivityTrackerGate>}/);
  const nav = src("components/layout/DashboardLayout.jsx");
  const core = nav.slice(nav.indexOf("{ id: 'core'"), nav.indexOf("{ id: 'compliance'"));
  assert.match(core, /path: '\/activity-tracker', icon: Activity, label: 'Activity Tracker', permission: \['can_view_staff_activity', 'can_view_reports'\]/);
  assert.doesNotMatch(nav, /path: '\/staff-activity'/);
  const page = src("pages/ActivityTracker.jsx");
  assert.match(page, /flag: 'can_view_staff_activity'/);
  assert.match(page, /flag: 'can_view_reports'/);
  assert.match(page, /<StaffActivity embedded \/>/);
  assert.match(src("lib/permissionCatalog.js"), /key: 'can_view_staff_activity', label: 'Team Activity'/);
  assert.match(page, /<Reports actionsTarget={actionsEl} \/>/);
});
