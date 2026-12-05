import { useCallback, useEffect, useMemo, useState } from "react";
import { Menu } from "lucide-react";
import { api, formatFriendlyApiError } from "./api/client";
import type { ActiveLabResponse, LabSummary } from "./api/types";
import { NetlabLogo } from "./components/NetlabLogo";
import { Sidebar, type PageRoute } from "./components/Sidebar";
import { StatusBadge } from "./components/StatusBadge";
import { useLabState } from "./hooks/useLabState";
import { shouldShowOnboarding } from "./lib/labs";
import { ChaosPage } from "./pages/ChaosPage";
import { ControlPage } from "./pages/ControlPage";
import { LabsPage } from "./pages/LabsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PolicyPage } from "./pages/PolicyPage";
import { RoutingPage } from "./pages/RoutingPage";
import { TestsPage } from "./pages/TestsPage";
import { TopologyPage } from "./pages/TopologyPage";

function normalizeRoute(pathname: string): PageRoute {
  if (
    pathname === "/labs" ||
    pathname === "/overview" ||
    pathname === "/topology" ||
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
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [onboardingDismissed, setOnboardingDismissed] = useState(false);

  const [labs, setLabs] = useState<LabSummary[]>([]);
  const [labsLoading, setLabsLoading] = useState(true);
  const [labsError, setLabsError] = useState<string | null>(null);
  const [activeLab, setActiveLab] = useState<ActiveLabResponse | null>(null);
  const [switchingLab, setSwitchingLab] = useState(false);

  const { snapshot, loading, error, wsState, refresh } = useLabState();

  const refreshLabs = useCallback(async () => {
    try {
      const [list, active] = await Promise.all([api.listLabs(), api.getActiveLab()]);
      setLabs(list);
      setActiveLab(active);
      setLabsError(null);
    } catch (err) {
      setLabsError(formatFriendlyApiError(err));
    } finally {
      setLabsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshLabs();
  }, [refreshLabs]);

  useEffect(() => {
    if (snapshot && activeLab && snapshot.running !== activeLab.running) {
      setActiveLab((prev) => (prev ? { ...prev, running: snapshot.running } : prev));
      void refreshLabs();
    }
  }, [snapshot, activeLab, refreshLabs]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const onPopState = () => setRoute(normalizeRoute(window.location.pathname));
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    if (!drawerOpen) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setDrawerOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen]);

  const navigate = useCallback((next: PageRoute) => {
    window.history.pushState({}, "", next);
    setRoute(next);
  }, []);

  const handleSwitchLab = useCallback(
    async (name: string) => {
      setSwitchingLab(true);
      setLabsError(null);
      try {
        const updated = await api.setActiveLab(name);
        setActiveLab(updated);
        await Promise.all([refreshLabs(), refresh()]);
      } catch (err) {
        setLabsError(formatFriendlyApiError(err));
      } finally {
        setSwitchingLab(false);
      }
    },
    [refresh, refreshLabs],
  );

  const activeLabName = activeLab?.name ?? labs.find((l) => l.active)?.name ?? "sample";
  const activeLabRunning = snapshot?.running ?? activeLab?.running ?? false;
  const activeLabMeta = useMemo(
    () => labs.find((l) => l.name === activeLabName) ?? null,
    [labs, activeLabName],
  );

  const effectiveActiveState = activeLab ?? { name: activeLabName, running: activeLabRunning };
  const resolvedRoute: PageRoute =
    route === "/"
      ? !labsLoading && shouldShowOnboarding(effectiveActiveState, onboardingDismissed)
        ? "/labs"
        : "/topology"
      : route;

  const activeSnapshot = switchingLab ? null : snapshot;

  return (
    <div className="app-shell">
      <header className="mobile-topbar">
        <div className="mobile-topbar-left">
          <button
            type="button"
            className="btn"
            aria-label="Open navigation menu"
            aria-expanded={drawerOpen}
            aria-controls="primary-sidebar"
            onClick={() => setDrawerOpen((prev) => !prev)}
          >
            <Menu size={18} aria-hidden="true" />
          </button>
          <a
            href="/labs"
            className="brand-link"
            onClick={(event) => {
              event.preventDefault();
              navigate("/labs");
            }}
          >
            <NetlabLogo size={20} className="brand-logo" />
            <span>netlab</span>
          </a>
        </div>
        <StatusBadge
          label={activeLabRunning ? `${activeLabName}: running` : `${activeLabName}: stopped`}
          tone={activeLabRunning ? "success" : "neutral"}
        />
      </header>

      <Sidebar
        activeRoute={resolvedRoute}
        onNavigate={navigate}
        labs={labs}
        activeLabName={activeLabName}
        activeLabRunning={activeLabRunning}
        switchingLab={switchingLab}
        onSwitchLab={(name) => void handleSwitchLab(name)}
        wsState={wsState}
        theme={theme}
        onToggleTheme={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
        drawerOpen={drawerOpen}
        onCloseDrawer={() => setDrawerOpen(false)}
      />

      <main className="main-content">
        {resolvedRoute === "/labs" ? (
          <LabsPage
            labs={labs}
            labsLoading={labsLoading}
            labsError={labsError}
            activeLabName={activeLabName}
            onRefreshLabs={refreshLabs}
            onSwitchLab={handleSwitchLab}
            onRefreshState={refresh}
            onDismissOnboarding={() => setOnboardingDismissed(true)}
            onNavigate={navigate}
          />
        ) : null}

        {resolvedRoute === "/overview" ? (
          <OverviewPage
            activeLabName={activeLabName}
            activeLabMeta={activeLabMeta}
            snapshot={activeSnapshot}
            onNavigate={navigate}
          />
        ) : null}

        {resolvedRoute === "/topology" ? (
          <TopologyPage
            activeLabName={activeLabName}
            snapshot={activeSnapshot}
            loading={loading || switchingLab}
            error={error}
            theme={theme}
            onRefresh={refresh}
            onNavigate={navigate}
          />
        ) : null}

        {resolvedRoute === "/routing" ? (
          <RoutingPage snapshot={activeSnapshot} onNavigate={navigate} />
        ) : null}

        {resolvedRoute === "/policy" ? <PolicyPage onNavigate={navigate} /> : null}

        {resolvedRoute === "/tests" ? <TestsPage onNavigate={navigate} /> : null}

        {resolvedRoute === "/control" ? (
          <ControlPage snapshot={activeSnapshot} onRefresh={refresh} />
        ) : null}

        {resolvedRoute === "/chaos" ? (
          <ChaosPage snapshot={activeSnapshot} theme={theme} onRefresh={refresh} onNavigate={navigate} />
        ) : null}
      </main>
    </div>
  );
}
