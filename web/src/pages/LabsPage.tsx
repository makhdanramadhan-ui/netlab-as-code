import { useCallback, useRef, useState } from "react";
import { FilePlus2, Play, Trash2, Upload } from "lucide-react";
import { ApiClientError, api, formatFriendlyApiError } from "../api/client";
import type {
  ImportKind,
  JobStatus,
  LabFileInfo,
  LabSummary,
  RouterPlatform,
} from "../api/types";
import { JobLogPanel } from "../components/JobLogPanel";
import { StatusBadge } from "../components/StatusBadge";
import type { PageRoute } from "../components/Sidebar";
import { useJobStream } from "../hooks/useJobStream";
import { isJobActive } from "../lib/jobLog";
import {
  formatLabSourceLabel,
  splitLabsByCategory,
  validateImportForm,
  validateLabName,
} from "../lib/labs";

interface LabsPageProps {
  labs: LabSummary[];
  labsLoading: boolean;
  labsError: string | null;
  activeLabName: string;
  onRefreshLabs: () => Promise<void>;
  onSwitchLab: (name: string) => Promise<void>;
  onRefreshState: () => Promise<void>;
  onDismissOnboarding: () => void;
  onNavigate: (path: PageRoute) => void;
}

export function LabsPage({
  labs,
  labsLoading,
  labsError,
  activeLabName,
  onRefreshLabs,
  onSwitchLab,
  onRefreshState,
  onDismissOnboarding,
  onNavigate,
}: LabsPageProps) {
  const { examples, userLabs } = splitLabsByCategory(labs);

  const [actionError, setActionError] = useState<string | null>(null);
  const [pktHint, setPktHint] = useState<string | null>(null);
  const [otherRunningConflict, setOtherRunningConflict] = useState<string | null>(null);

  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [activeJobTitle, setActiveJobTitle] = useState("Lab Job Output");
  const [activeJobInitialStatus, setActiveJobInitialStatus] = useState<JobStatus>("queued");
  const [pendingStartLab, setPendingStartLab] = useState<string | null>(null);
  const [pendingImportLab, setPendingImportLab] = useState<string | null>(null);

  const [importKind, setImportKind] = useState<ImportKind>("pkt");
  const [importPlatform, setImportPlatform] = useState<RouterPlatform>("frr");
  const [importName, setImportName] = useState("");
  const [importFiles, setImportFiles] = useState<File[]>([]);
  const [importErrors, setImportErrors] = useState<{ name?: string; files?: string }>({});
  const [dragActive, setDragActive] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [createName, setCreateName] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [createBusy, setCreateBusy] = useState(false);
  const [createdLab, setCreatedLab] = useState<{ name: string; files: LabFileInfo[] } | null>(null);

  const [reportModal, setReportModal] = useState<{ name: string; markdown: string } | null>(null);
  const [confirmDeleteName, setConfirmDeleteName] = useState<string | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const handleJobFinished = useCallback(
    async (finalStatus: { status: JobStatus }) => {
      await Promise.all([onRefreshLabs(), onRefreshState()]);
      if (finalStatus.status === "succeeded" && pendingImportLab) {
        const importedName = pendingImportLab;
        setPendingImportLab(null);
        try {
          const rep = await api.getLabReport(importedName);
          setReportModal({ name: importedName, markdown: rep.markdown });
        } catch {
          // Report may not exist if importer skipped it.
        }
      } else {
        setPendingImportLab(null);
      }
      setPendingStartLab(null);
    },
    [onRefreshLabs, onRefreshState, pendingImportLab],
  );

  const { jobState, streamError } = useJobStream(
    activeJobId,
    activeJobInitialStatus,
    handleJobFinished,
  );
  const jobBusy = jobState ? isJobActive(jobState.status) : false;

  const startLab = async (name: string) => {
    setActionError(null);
    setOtherRunningConflict(null);
    setPendingStartLab(name);
    try {
      if (name !== activeLabName) {
        await onSwitchLab(name);
      }
      const accepted = await api.labUp();
      setActiveJobTitle(`Starting ${name}`);
      setActiveJobInitialStatus(accepted.status);
      setActiveJobId(accepted.job_id);
      onDismissOnboarding();
    } catch (err) {
      if (err instanceof ApiClientError && err.code === "other_lab_running") {
        setOtherRunningConflict(name);
      }
      setActionError(formatFriendlyApiError(err));
      setPendingStartLab(null);
    }
  };

  const stopLab = async (name: string) => {
    setActionError(null);
    try {
      if (name !== activeLabName) {
        await onSwitchLab(name);
      }
      const accepted = await api.labDown();
      setActiveJobTitle(`Stopping ${name}`);
      setActiveJobInitialStatus(accepted.status);
      setActiveJobId(accepted.job_id);
    } catch (err) {
      setActionError(formatFriendlyApiError(err));
    }
  };

  const stopActiveThenStart = async (targetName: string) => {
    setActionError(null);
    setOtherRunningConflict(null);
    try {
      await api.labDown();
      await onRefreshLabs();
      await startLab(targetName);
    } catch (err) {
      setActionError(formatFriendlyApiError(err));
    }
  };

  const openLab = async (name: string) => {
    setActionError(null);
    try {
      if (name !== activeLabName) {
        await onSwitchLab(name);
      }
      onDismissOnboarding();
      onNavigate("/topology");
    } catch (err) {
      setActionError(formatFriendlyApiError(err));
    }
  };

  const handleImportSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const errs = validateImportForm({
      name: importName,
      kind: importKind,
      files: importFiles,
    });
    setImportErrors(errs);
    if (errs.name || errs.files) {
      return;
    }

    const cleanedName = importName.trim();
    setImportBusy(true);
    setActionError(null);
    setPktHint(null);
    try {
      const accepted = await api.importLab({
        name: cleanedName,
        kind: importKind,
        routerPlatform: importPlatform,
        files: importFiles,
      });
      setPendingImportLab(cleanedName);
      setActiveJobTitle(`Importing ${cleanedName}`);
      setActiveJobInitialStatus(accepted.status);
      setActiveJobId(accepted.job_id);
      setImportName("");
      setImportFiles([]);
    } catch (err) {
      if (err instanceof ApiClientError && err.code === "pkt_tool_missing") {
        setPktHint(err.message);
      } else {
        setActionError(formatFriendlyApiError(err));
      }
    } finally {
      setImportBusy(false);
    }
  };

  const handleCreateSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const nameErr = validateLabName(createName);
    setCreateError(nameErr);
    if (nameErr) {
      return;
    }
    const cleanedName = createName.trim();
    setCreateBusy(true);
    setActionError(null);
    try {
      await api.createLab(cleanedName);
      const files = await api.getLabFiles(cleanedName);
      setCreatedLab({ name: cleanedName, files });
      setCreateName("");
      await onRefreshLabs();
    } catch (err) {
      setActionError(formatFriendlyApiError(err));
    } finally {
      setCreateBusy(false);
    }
  };

  const handleViewReport = async (name: string) => {
    setActionError(null);
    try {
      const rep = await api.getLabReport(name);
      setReportModal({ name, markdown: rep.markdown });
    } catch (err) {
      setActionError(formatFriendlyApiError(err));
    }
  };

  const handleDeleteLab = async (name: string) => {
    setDeleteBusy(true);
    setActionError(null);
    try {
      await api.deleteLab(name);
      setConfirmDeleteName(null);
      if (reportModal?.name === name) {
        setReportModal(null);
      }
      await Promise.all([onRefreshLabs(), onRefreshState()]);
    } catch (err) {
      setActionError(formatFriendlyApiError(err));
    } finally {
      setDeleteBusy(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <header className="welcome-hero">
        <div className="page-header">
          <div>
            <h1 className="page-title">Labs</h1>
            <p className="welcome-lead">
              Emulate real router software in Docker, define networks and firewall policy as YAML
              code, run automated verification tests, and deploy to physical devices.
            </p>
          </div>
          <button
            type="button"
            className="btn"
            onClick={() => {
              onDismissOnboarding();
              onNavigate("/topology");
            }}
          >
            Go to Topology
          </button>
        </div>
        <p className="requirements-line">
          Requirements: Linux or WSL2 with Docker and containerlab; KVM enabled for RouterOS nodes.
        </p>
      </header>

      {labsError || actionError || streamError ? (
        <div className="banner banner-error" role="alert">
          <div className="page-header">
            <span>{actionError ?? streamError ?? labsError}</span>
            {otherRunningConflict ? (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void stopActiveThenStart(otherRunningConflict)}
              >
                Stop active lab and start {otherRunningConflict}
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {pktHint ? (
        <div className="banner banner-warning" role="alert">
          <strong>Packet Tracer converter not installed:</strong> {pktHint}
        </div>
      ) : null}

      <section className="choice-grid" aria-label="Get started">
        <article className="choice-card">
          <div className="choice-card-header">
            <Play size={18} className="choice-card-icon" aria-hidden="true" />
            <h2 className="choice-card-title">Start an example lab</h2>
          </div>
          <p className="choice-card-desc">
            Launch a ready-made topology with OSPF, VLANs, firewall policy, and pytest expectations.
          </p>
          <div className="example-list">
            {labsLoading && examples.length === 0 ? (
              <p className="empty-state">Loading labs...</p>
            ) : examples.length === 0 ? (
              <p className="empty-state">No example labs found.</p>
            ) : (
              examples.map((lab) => (
                <div key={lab.name} className="example-item">
                  <div className="example-item-top">
                    <span className="mono" style={{ fontWeight: 600 }}>
                      {lab.title || lab.name}
                    </span>
                    <div className="btn-group">
                      <StatusBadge label="Example" tone="neutral" />
                      {lab.running ? <StatusBadge label="running" tone="success" /> : null}
                    </div>
                  </div>
                  <p className="choice-card-desc">{lab.description}</p>
                  <div className="example-item-meta">
                    <span className="mono">
                      {lab.nodes} nodes • {lab.links} links
                    </span>
                    <div className="btn-group">
                      {lab.running ? (
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => void openLab(lab.name)}
                        >
                          Open
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={jobBusy}
                          onClick={() => void startLab(lab.name)}
                        >
                          {pendingStartLab === lab.name && jobBusy ? "Starting..." : "Start"}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </article>

        <article className="choice-card">
          <div className="choice-card-header">
            <Upload size={18} className="choice-card-icon" aria-hidden="true" />
            <h2 className="choice-card-title">Import from Packet Tracer or Cisco configs</h2>
          </div>
          <p className="choice-card-desc">
            Convert a <span className="mono">.pkt</span> file or Cisco running-configs into a
            runnable lab.
          </p>
          <form className="form-stack" onSubmit={(e) => void handleImportSubmit(e)} noValidate>
            <div className="segmented-control" role="group" aria-label="Import source type">
              <button
                type="button"
                className="segmented-btn"
                aria-pressed={importKind === "pkt"}
                onClick={() => {
                  setImportKind("pkt");
                  setImportErrors({});
                }}
              >
                Packet Tracer (.pkt)
              </button>
              <button
                type="button"
                className="segmented-btn"
                aria-pressed={importKind === "configs"}
                onClick={() => {
                  setImportKind("configs");
                  setImportErrors({});
                }}
              >
                Cisco configs
              </button>
            </div>

            <div
              className={`dropzone${dragActive ? " dropzone-active" : ""}`}
              role="button"
              tabIndex={0}
              aria-label="Choose or drop import files"
              onClick={() => fileInputRef.current?.click()}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragActive(false);
                const dropped = Array.from(e.dataTransfer.files);
                if (dropped.length > 0) {
                  setImportFiles(dropped);
                  setImportErrors((prev) => ({ ...prev, files: undefined }));
                }
              }}
            >
              <input
                ref={fileInputRef}
                type="file"
                hidden
                multiple={importKind === "configs"}
                accept={importKind === "pkt" ? ".pkt,.zip" : ".cfg,.txt,.conf,.zip"}
                onChange={(e) => {
                  const chosen = Array.from(e.target.files ?? []);
                  setImportFiles(chosen);
                  setImportErrors((prev) => ({ ...prev, files: undefined }));
                }}
              />
              <span>
                {importFiles.length > 0
                  ? importFiles.map((f) => f.name).join(", ")
                  : importKind === "pkt"
                    ? "Drop a .pkt or .zip file here, or click to browse"
                    : "Drop .cfg/.txt/.conf files or a .zip here, or click to browse"}
              </span>
            </div>
            {importErrors.files ? (
              <span className="field-error" role="alert">
                {importErrors.files}
              </span>
            ) : null}

            <div className="field-row">
              <label className="field-label" style={{ flex: 1 }}>
                Lab name
                <input
                  type="text"
                  className="form-input mono"
                  placeholder="campus-core"
                  value={importName}
                  onChange={(e) => {
                    setImportName(e.target.value);
                    setImportErrors((prev) => ({ ...prev, name: undefined }));
                  }}
                />
              </label>
              <label className="field-label">
                Router platform
                <select
                  aria-label="Router platform"
                  value={importPlatform}
                  onChange={(e) => setImportPlatform(e.target.value as RouterPlatform)}
                >
                  <option value="frr">FRR</option>
                  <option value="routeros">RouterOS</option>
                </select>
              </label>
            </div>
            {importErrors.name ? (
              <span className="field-error" role="alert">
                {importErrors.name}
              </span>
            ) : null}

            <div style={{ marginTop: "auto" }}>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={importBusy || jobBusy}
              >
                {importBusy ? "Uploading..." : "Import lab"}
              </button>
            </div>
          </form>
        </article>

        <article className="choice-card">
          <div className="choice-card-header">
            <FilePlus2 size={18} className="choice-card-icon" aria-hidden="true" />
            <h2 className="choice-card-title">Create from template</h2>
          </div>
          <p className="choice-card-desc">
            Scaffold a clean <span className="mono">labs/&lt;name&gt;/</span> directory with
            starter topology, host vars, firewall policy, and expectations.
          </p>
          <form className="form-stack" onSubmit={(e) => void handleCreateSubmit(e)} noValidate>
            <label className="field-label">
              Lab name
              <input
                type="text"
                className="form-input mono"
                placeholder="edge-test"
                value={createName}
                onChange={(e) => {
                  setCreateName(e.target.value);
                  setCreateError(null);
                }}
              />
            </label>
            {createError ? (
              <span className="field-error" role="alert">
                {createError}
              </span>
            ) : null}

            {createdLab ? (
              <div className="banner banner-info" style={{ fontSize: 12 }}>
                <div style={{ fontWeight: 600, marginBottom: 6 }}>
                  Created <span className="mono">{createdLab.name}</span>. Edit these files:
                </div>
                <ul style={{ margin: "0 0 8px 16px", padding: 0 }}>
                  {createdLab.files.map((f) => (
                    <li key={f.path}>
                      <span className="mono">{f.path}</span> — {f.purpose}
                    </li>
                  ))}
                </ul>
                <div className="mono">
                  make up LAB={createdLab.name} &amp;&amp; make deploy LAB={createdLab.name}
                </div>
              </div>
            ) : null}

            <div style={{ marginTop: "auto" }}>
              <button type="submit" className="btn btn-primary" disabled={createBusy}>
                {createBusy ? "Creating..." : "Create lab"}
              </button>
            </div>
          </form>
        </article>
      </section>

      {activeJobId ? (
        <JobLogPanel
          title={activeJobTitle}
          jobId={activeJobId}
          jobState={jobState}
          emptyMessage="Waiting for job output..."
        />
      ) : null}

      {reportModal ? (
        <section className="panel" aria-label={`Import report for ${reportModal.name}`}>
          <div className="panel-header">
            <h2 className="panel-title">Import Report: {reportModal.name}</h2>
            <div className="btn-group">
              <button
                type="button"
                className="btn btn-primary"
                disabled={jobBusy}
                onClick={() => void startLab(reportModal.name)}
              >
                Start this lab
              </button>
              <button type="button" className="btn" onClick={() => setReportModal(null)}>
                Close
              </button>
            </div>
          </div>
          <pre className="report-box mono">{reportModal.markdown}</pre>
        </section>
      ) : null}

      <section className="panel" aria-label="Your labs">
        <div className="panel-header">
          <h2 className="panel-title">Your labs</h2>
          <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
            {userLabs.length} {userLabs.length === 1 ? "lab" : "labs"}
          </span>
        </div>

        {userLabs.length === 0 ? (
          <p className="empty-state">
            No custom or imported labs yet. Import a Packet Tracer file or create a lab from the
            template above.
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Source</th>
                  <th>Topology</th>
                  <th>State</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {userLabs.map((lab) => (
                  <tr key={lab.name}>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      {lab.name}
                    </td>
                    <td>
                      <StatusBadge label={formatLabSourceLabel(lab)} tone="neutral" />
                    </td>
                    <td className="mono">
                      {lab.nodes} nodes, {lab.links} links
                    </td>
                    <td>
                      <StatusBadge
                        label={lab.running ? "running" : "stopped"}
                        tone={lab.running ? "success" : "neutral"}
                      />
                    </td>
                    <td>
                      <div className="btn-group">
                        <button type="button" className="btn" onClick={() => void openLab(lab.name)}>
                          Open
                        </button>
                        {lab.running ? (
                          <button
                            type="button"
                            className="btn btn-danger"
                            disabled={jobBusy}
                            onClick={() => void stopLab(lab.name)}
                          >
                            Stop
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-primary"
                            disabled={jobBusy}
                            onClick={() => void startLab(lab.name)}
                          >
                            Start
                          </button>
                        )}
                        {lab.has_import_report ? (
                          <button
                            type="button"
                            className="btn"
                            onClick={() => void handleViewReport(lab.name)}
                          >
                            View report
                          </button>
                        ) : null}
                        {confirmDeleteName === lab.name ? (
                          <>
                            <button
                              type="button"
                              className="btn btn-danger"
                              disabled={deleteBusy}
                              onClick={() => void handleDeleteLab(lab.name)}
                            >
                              {deleteBusy ? "Deleting..." : "Confirm delete"}
                            </button>
                            <button
                              type="button"
                              className="btn"
                              onClick={() => setConfirmDeleteName(null)}
                            >
                              Cancel
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            className="btn"
                            disabled={lab.running}
                            title={
                              lab.running
                                ? "Stop the lab before deleting it"
                                : `Delete ${lab.name}`
                            }
                            aria-label={`Delete ${lab.name}`}
                            onClick={() => setConfirmDeleteName(lab.name)}
                          >
                            <Trash2 size={14} aria-hidden="true" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
