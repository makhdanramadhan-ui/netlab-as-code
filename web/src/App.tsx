import { useEffect, useState } from "react";
import { StatusBadge } from "./components/StatusBadge";
import { useLabState } from "./hooks/useLabState";
import { ChaosPage } from "./pages/ChaosPage";
import { ControlPage } from "./pages/ControlPage";
import { PolicyPage } from "./pages/PolicyPage";
import { RoutingPage } from "./pages/RoutingPage";
import { TestsPage } from "./pages/TestsPage";
import { TopologyPage } from "./pages/TopologyPage";

type PageRoute = "/" | "/routing" | "/policy" | "/tests" | "/control" | "/chaos";

const NAV_ITEMS: Array<{ path: PageRoute; label: string }> = [
  { path: "/", label: "Topology" },
  { path: "/routing", label: "Routing" },
  { path: "/policy", label: "Policy" },
  { path: "/tests", label: "Tests" },
  { path: "/control", label: "Control" },
  { path: "/chaos", label: "Chaos" },
];

function normalizeRoute(pathname: string): PageRoute {
  if (
    pathname === "/routing" ||
    pathname === "/policy" ||
    pathname === "/tests" ||
    pathname === "/control" ||
    pathname === "/chaos"
  ) {
    return pathname;
  }
  return "/";
}

export function App() {
  const [route, setRoute] = useState<PageRoute>(() => normalizeRoute(window.location.pathname));
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const { snapshot, loading, error, wsState, refresh } = useLabState();

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const onPopState = () => setRoute(normalizeRoute(window.location.pathname));
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = (next: PageRoute) => {
    if (next !== route) {
      window.history.pushState({}, "", next);
      setRoute(next);
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-group">
          <h2 className="brand-title mono">netlab-as-code</h2>
          <nav className="nav-links" aria-label="Primary navigation">
            {NAV_ITEMS.map((item) => (
              <a
                key={item.path}
                href={item.path}
                className="nav-link"
                aria-current={route === item.path ? "page" : undefined}
                onClick={(event) => {
                  event.preventDefault();
                  navigate(item.path);
                }}
              >
                {item.label}
              </a>
            ))}
          </nav>
        </div>

        <div className="topbar-meta">
          <StatusBadge
            label={snapshot?.running ? "Lab: running" : "Lab: stopped"}
            tone={snapshot?.running ? "success" : "neutral"}
          />
          <StatusBadge
            label={`Stream: ${wsState}`}
            tone={
              wsState === "connected" ? "success" : wsState === "connecting" ? "warning" : "danger"
            }
          />
          <button
            type="button"
            className="btn"
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
          >
            {theme === "dark" ? "Light" : "Dark"}
          </button>
        </div>
      </header>

      <main className="main-content">
        {route === "/" ? (
          <TopologyPage
            snapshot={snapshot}
            loading={loading}
            error={error}
            theme={theme}
            onRefresh={refresh}
          />
        ) : null}
        {route === "/routing" ? <RoutingPage snapshot={snapshot} /> : null}
        {route === "/policy" ? <PolicyPage /> : null}
        {route === "/tests" ? <TestsPage /> : null}
        {route === "/control" ? <ControlPage snapshot={snapshot} onRefresh={refresh} /> : null}
        {route === "/chaos" ? (
          <ChaosPage snapshot={snapshot} theme={theme} onRefresh={refresh} />
        ) : null}
      </main>
    </div>
  );
}
