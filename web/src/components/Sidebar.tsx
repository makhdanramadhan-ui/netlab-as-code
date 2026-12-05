import {
  Activity,
  FlaskConical,
  FolderKanban,
  LayoutDashboard,
  Moon,
  Network,
  Route,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  X,
} from "lucide-react";
import type { LabSummary } from "../api/types";
import type { WsConnectionState } from "../hooks/useLabState";
import { NetlabLogo } from "./NetlabLogo";
import { StatusBadge } from "./StatusBadge";

export type PageRoute =
  | "/"
  | "/labs"
  | "/overview"
  | "/topology"
  | "/routing"
  | "/policy"
  | "/tests"
  | "/control"
  | "/chaos";

interface NavItem {
  path: PageRoute;
  label: string;
  icon: typeof Network;
}

const LAB_NAV_ITEMS: NavItem[] = [
  { path: "/overview", label: "Overview", icon: LayoutDashboard },
  { path: "/topology", label: "Topology", icon: Network },
  { path: "/routing", label: "Routing", icon: Route },
  { path: "/policy", label: "Policy", icon: ShieldCheck },
];

const OPERATE_NAV_ITEMS: NavItem[] = [
  { path: "/tests", label: "Tests", icon: FlaskConical },
  { path: "/control", label: "Control", icon: SlidersHorizontal },
  { path: "/chaos", label: "Chaos", icon: Activity },
];

interface SidebarProps {
  activeRoute: PageRoute;
  onNavigate: (path: PageRoute) => void;
  labs: LabSummary[];
  activeLabName: string;
  activeLabRunning: boolean;
  switchingLab: boolean;
  onSwitchLab: (name: string) => void;
  wsState: WsConnectionState;
  theme: "dark" | "light";
  onToggleTheme: () => void;
  drawerOpen: boolean;
  onCloseDrawer: () => void;
}

export function Sidebar({
  activeRoute,
  onNavigate,
  labs,
  activeLabName,
  activeLabRunning,
  switchingLab,
  onSwitchLab,
  wsState,
  theme,
  onToggleTheme,
  drawerOpen,
  onCloseDrawer,
}: SidebarProps) {
  const renderLink = (item: NavItem) => {
    const Icon = item.icon;
    const isCurrent = activeRoute === item.path;
    return (
      <a
        key={item.path}
        href={item.path}
        className="nav-link"
        title={item.label}
        aria-label={item.label}
        aria-current={isCurrent ? "page" : undefined}
        onClick={(event) => {
          event.preventDefault();
          onNavigate(item.path);
          onCloseDrawer();
        }}
      >
        <Icon size={16} className="nav-icon" aria-hidden="true" />
        <span className="nav-label">{item.label}</span>
      </a>
    );
  };

  return (
    <>
      {drawerOpen ? (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={onCloseDrawer}
        />
      ) : null}
      <aside
        id="primary-sidebar"
        className={`sidebar${drawerOpen ? " sidebar-open" : ""}`}
        aria-label="Sidebar"
      >
        <div className="sidebar-inner">
          <div className="sidebar-top">
          <div className="sidebar-brand">
            <a
              href="/labs"
              className="brand-link"
              onClick={(event) => {
                event.preventDefault();
                onNavigate("/labs");
                onCloseDrawer();
              }}
            >
              <NetlabLogo size={22} className="brand-logo" />
              <span className="brand-wordmark">netlab</span>
            </a>
            <button
              type="button"
              className="btn drawer-close-btn"
              aria-label="Close navigation menu"
              onClick={onCloseDrawer}
            >
              <X size={16} aria-hidden="true" />
            </button>
          </div>

          <nav className="sidebar-nav" aria-label="Primary navigation">
            <div className="nav-section">
              {renderLink({ path: "/labs", label: "Labs", icon: FolderKanban })}
            </div>

            <div className="nav-section">
              <div className="nav-section-label">Lab</div>
              {LAB_NAV_ITEMS.map(renderLink)}
            </div>

            <div className="nav-section">
              <div className="nav-section-label">Operate</div>
              {OPERATE_NAV_ITEMS.map(renderLink)}
            </div>
          </nav>
        </div>

        <div className="sidebar-footer">
          <div className="lab-switcher">
            <div className="lab-switcher-header">
              <span>Active lab</span>
              <span
                className={`status-dot ${activeLabRunning ? "status-dot-running" : "status-dot-stopped"}`}
                title={activeLabRunning ? "Running" : "Stopped"}
                aria-label={activeLabRunning ? "Lab: running" : "Lab: stopped"}
              />
            </div>
            <select
              aria-label="Switch active lab"
              className="lab-select mono"
              value={activeLabName}
              disabled={switchingLab || labs.length === 0}
              onChange={(event) => onSwitchLab(event.target.value)}
            >
              {labs.length === 0 ? (
                <option value={activeLabName || "sample"}>{activeLabName || "sample"}</option>
              ) : (
                labs.map((lab) => (
                  <option key={lab.name} value={lab.name}>
                    {lab.name}
                    {lab.example ? " (Example)" : ""}
                    {lab.running ? " • running" : ""}
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="sidebar-meta-row">
            <div className="stream-badge-wrap">
              <StatusBadge
                label={`Stream: ${wsState}`}
                tone={
                  wsState === "connected" ? "success" : wsState === "connecting" ? "warning" : "danger"
                }
              />
            </div>
            <button
              type="button"
              className="btn theme-toggle-btn"
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              onClick={onToggleTheme}
            >
              {theme === "dark" ? <Sun size={14} aria-hidden="true" /> : <Moon size={14} aria-hidden="true" />}
              <span className="theme-label">{theme === "dark" ? "Light" : "Dark"}</span>
            </button>
          </div>
        </div>
        </div>
      </aside>
    </>
  );
}
