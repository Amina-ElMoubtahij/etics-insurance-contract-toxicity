import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { AppShell } from './components/AppShell.jsx';
import { DashboardBI } from './components/DashboardBI.jsx';
import { ErrorBanner } from './components/ErrorBanner.jsx';
import { HomeOverview } from './components/HomeOverview.jsx';
import { Step1Depot } from './components/Step1Depot.jsx';
import { Step2SelectionCG } from './components/Step2SelectionCG.jsx';
import { Step3Rapport } from './components/Step3Rapport.jsx';
import { associateCg, uploadCgPdf, uploadCp } from './api/client.js';

const ACTIVE_DOSSIER_STORAGE_KEY = 'etics_active_dossier_v1';

const initialWorkflow = {
  step: 'depot', screen: 'overview', file: null, cp: null, selectedCgId: null,
  rapportId: null, isLoading: false, error: '', demoMode: false,
};

function loadSavedWorkflow() {
  try {
    const raw = window.localStorage.getItem(ACTIVE_DOSSIER_STORAGE_KEY);
    if (!raw) return initialWorkflow;
    const saved = JSON.parse(raw);
    if (!saved || saved.rapportId == null) return initialWorkflow;
    const label = saved.filename || `Rapport #${saved.rapportId}`;
    const screen = saved.view === 'report' ? 'flow' : saved.view === 'dashboard' ? 'dashboard' : 'overview';
    const step = saved.view === 'report' || saved.view === 'dashboard' ? 'rapport' : 'depot';
    return {
      ...initialWorkflow,
      rapportId: saved.rapportId,
      selectedCgId: saved.cgId ?? null,
      screen,
      step,
      cp: {
        cp_id: saved.cpId ?? null,
        filename: label,
        metadonnees: { assureur: saved.assureur ?? null },
      },
    };
  } catch {
    return initialWorkflow;
  }
}

export default function App() {
  const [workflow, setWorkflow] = useState(loadSavedWorkflow);
  const requestInProgress = useRef(false);
  const reduceMotion = useReducedMotion();

  useEffect(() => {
    if (workflow.rapportId == null) return;
    const view = workflow.screen === 'dashboard'
      ? 'dashboard'
      : workflow.screen === 'flow' && workflow.step === 'rapport'
        ? 'report'
        : 'overview';
    try {
      window.localStorage.setItem(ACTIVE_DOSSIER_STORAGE_KEY, JSON.stringify({
        rapportId: workflow.rapportId,
        cpId: workflow.cp?.cp_id ?? null,
        cgId: workflow.selectedCgId ?? null,
        filename: workflow.cp?.filename ?? null,
        assureur: workflow.cp?.metadonnees?.assureur ?? workflow.cp?.assureur ?? null,
        view,
      }));
    } catch {
      // Ignore storage quota or private-mode errors
    }
  }, [workflow.rapportId, workflow.cp, workflow.selectedCgId, workflow.screen, workflow.step]);

  async function handleCpSubmit(file) {
    if (requestInProgress.current) return;
    requestInProgress.current = true;
    setWorkflow(current => ({ ...current, file, error: '', isLoading: true }));
    try {
      const cp = await uploadCp(file);
      if (cp?.cp_id == null) throw new Error('La réponse API ne contient pas cp_id.');
      const needsCg = cp.statut === 'cg_requise' || cp.status === 'cg_requise';
      const reportId = cp.rapport_id ?? cp.report_id;
      if (!needsCg && reportId == null) throw new Error('La réponse API ne signale ni CG requise ni rapport prêt.');
      setWorkflow(current => ({
        ...current,
        cp,
        step: needsCg ? 'selection' : 'rapport',
        screen: 'flow',
        rapportId: reportId ?? null,
        demoMode: cp.mode === 'demo',
        isLoading: false,
      }));
    } catch (error) {
      setWorkflow(current => ({ ...current, isLoading: false, error: error.message || 'Erreur lors de l’envoi du document.' }));
    } finally { requestInProgress.current = false; }
  }

  async function handleStartAnalysis(selectedCgId) {
    if (!workflow.cp || requestInProgress.current || !selectedCgId) return;
    requestInProgress.current = true;
    setWorkflow(current => ({ ...current, error: '', isLoading: true, selectedCgId }));
    try {
      const result = await associateCg(workflow.cp.cp_id, selectedCgId);
      const rapportId = result.rapport_id ?? result.report_id;
      if (rapportId == null) throw new Error('L’API n’a pas retourné de rapport_id.');
      setWorkflow(current => ({
        ...current,
        step: 'rapport',
        screen: 'flow',
        rapportId,
        demoMode: current.demoMode || result.mode === 'demo',
        isLoading: false,
      }));
    } catch (error) {
      setWorkflow(current => ({ ...current, isLoading: false, error: error.message || 'Impossible de lancer l’analyse.' }));
    } finally { requestInProgress.current = false; }
  }

  async function handleCgUpload(cgFile) {
    if (!workflow.cp || requestInProgress.current || !cgFile) return;
    requestInProgress.current = true;
    setWorkflow(current => ({ ...current, error: '', isLoading: true }));
    try {
      const result = await uploadCgPdf(workflow.cp.cp_id, cgFile, {
        reference_attendue: workflow.cp.reference_cg,
        version_attendue: workflow.cp.version_cg,
      });
      const rapportId = result.rapport_id ?? result.report_id;
      if (rapportId == null) throw new Error('L’API n’a pas retourné de rapport_id.');
      setWorkflow(current => ({
        ...current,
        selectedCgId: result.cg_id ?? null,
        step: 'rapport',
        screen: 'flow',
        rapportId,
        demoMode: current.demoMode || result.mode === 'demo',
        isLoading: false,
      }));
    } catch (error) {
      setWorkflow(current => ({ ...current, isLoading: false, error: error.message || 'Erreur lors du dépôt des Conditions Générales.' }));
    } finally { requestInProgress.current = false; }
  }

  function handleOpenReport(item) {
    if (!item || item.id_rapport == null) return;
    const label = [item.assureur, item.produit].filter(Boolean).join(' — ') || `Rapport #${item.id_rapport}`;
    setWorkflow(current => ({
      ...current,
      cp: {
        cp_id: item.cp_id ?? null,
        filename: label,
        assureur: item.assureur ?? null,
        produit: item.produit ?? null,
        reference_cg: item.reference_cg ?? null,
        metadonnees: {
          assureur: item.assureur ?? null,
          type_assurance: item.produit ?? null,
          reference_cg: item.reference_cg ?? null,
        },
      },
      selectedCgId: item.cg_id ?? null,
      rapportId: item.id_rapport,
      screen: 'flow',
      step: 'rapport',
      error: '',
      isLoading: false,
    }));
  }

  function navigate(target) {
    if (target === 'overview') { setWorkflow(current => ({ ...current, screen: 'overview', error: '' })); return; }
    if (target === 'upload') { setWorkflow({ ...initialWorkflow, step: 'depot', screen: 'flow' }); return; }
    if (target === 'dashboard') { setWorkflow(current => ({ ...current, screen: 'dashboard', error: '' })); return; }
    if (target === 'report' && workflow.rapportId != null) setWorkflow(current => ({ ...current, screen: 'flow', step: 'rapport', error: '' }));
  }

  const shellScreen = workflow.screen === 'overview' || workflow.screen === 'dashboard'
    ? workflow.screen
    : workflow.step === 'selection' ? 'matching' : workflow.step === 'rapport' ? 'report' : 'upload';
  let content;
  if (workflow.screen === 'overview') content = (
    <HomeOverview
      cp={workflow.cp}
      rapportId={workflow.rapportId}
      onNavigate={navigate}
      onOpenReport={handleOpenReport}
      onModeDetected={isDemo => setWorkflow(current => (current.demoMode === isDemo ? current : { ...current, demoMode: isDemo }))}
    />
  );
  else if (workflow.screen === 'dashboard') content = <DashboardBI cpId={workflow.cp?.cp_id}/>;
  else if (workflow.step === 'selection') content = (
    <Step2SelectionCG
      cp={workflow.cp}
      isLoading={workflow.isLoading}
      onBack={() => setWorkflow(current => ({ ...current, step: 'depot', error: '' }))}
      onConfirm={handleStartAnalysis}
      onUploadCg={handleCgUpload}
    />
  );
  else if (workflow.step === 'rapport' && workflow.rapportId != null) content = (
    <Step3Rapport
      rapportId={workflow.rapportId}
      cpId={workflow.cp?.cp_id}
      onBack={() => setWorkflow(current => (
        (current.cp?.candidates?.length || current.cp?.cg_recommandees?.length)
          ? { ...current, screen: 'flow', step: 'selection' }
          : { ...current, screen: 'overview', error: '' }
      ))}
    />
  );
  else content = <Step1Depot initialFile={workflow.file} onSubmit={handleCpSubmit} isLoading={workflow.isLoading}/>;

  const viewKey = workflow.screen === 'dashboard' || workflow.screen === 'overview' ? workflow.screen : workflow.step;
  const transition = reduceMotion ? { duration: 0 } : { duration: .2, ease: 'easeOut' };
  return <AppShell screen={shellScreen} onNavigate={navigate} canOpenReport={workflow.rapportId != null} cpLabel={workflow.cp?.filename} demoMode={workflow.demoMode}>
    <AnimatePresence mode="wait"><motion.div key={viewKey} initial={reduceMotion ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, y: -6 }} transition={transition}>
      {workflow.error && <div className="mx-auto mb-5 max-w-6xl"><ErrorBanner message={workflow.error} onDismiss={() => setWorkflow(current => ({ ...current, error: '' }))}/></div>}
      {content}
    </motion.div></AnimatePresence>
  </AppShell>;
}
