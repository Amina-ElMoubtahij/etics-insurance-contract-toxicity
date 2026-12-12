import { useEffect, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import { AlertTriangle, ArrowLeft, ChevronDown, Download, FileText, RefreshCw, ShieldCheck, Sparkles } from 'lucide-react';
import { getReport } from '../api/client.js';
import { DashboardBI } from './DashboardBI.jsx';
import { ChatPanel } from './ChatPanel.jsx';
import { Badge } from './Badge.jsx';
import { ErrorBanner } from './ErrorBanner.jsx';
import { PageHeader } from './PageHeader.jsx';

const legalNotice = 'Ce rapport est généré automatiquement à titre informatif et ne constitue pas un avis juridique.';
const riskStyles = {
  FAIBLE: { tone: 'success', label: 'Risque faible' },
  MODERE: { tone: 'warning', label: 'Risque modéré' },
  ELEVE: { tone: 'danger', label: 'Risque élevé' },
};

export function Step3Rapport({ rapportId, cpId = rapportId, onBack }) {
  const [report, setReport] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState('');
  const [loadCount, setLoadCount] = useState(0);
  const reduceMotion = useReducedMotion();

  useEffect(() => {
    let active = true;
    setIsLoading(true);
    setReport(null);
    setError('');
    getReport(rapportId).then(result => {
      if (!active) return;
      setReport(result);
      setIsLoading(false);
    }).catch(reason => {
      if (!active) return;
      setError(reason?.message || 'Impossible de charger le rapport depuis l’API.');
      setIsLoading(false);
    });
    return () => { active = false; };
  }, [rapportId, loadCount]);

  if (isLoading) return <div className="mx-auto max-w-6xl"><PageHeader eyebrow="Étape 03 · Restitution" title="Préparation du rapport…" description="Récupération du rapport auprès de l’API."/><div className="glass flex min-h-48 items-center justify-center gap-3 rounded-2xl" role="status"><span className="h-5 w-5 animate-spin rounded-full border-2 border-primary/20 border-t-primary"/><span className="text-xs text-muted">Chargement des résultats…</span></div></div>;
  if (error) return <div className="mx-auto max-w-6xl"><PageHeader eyebrow="Étape 03 · Restitution" title="Le rapport n’est pas disponible." description="Aucun résultat local n’est substitué aux données de l’API."/><ErrorBanner message={error}/><div className="mt-4 flex flex-wrap gap-2"><button type="button" onClick={() => setLoadCount(value => value + 1)} className="btn-primary inline-flex min-h-10 items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-bold"><RefreshCw size={14}/>Réessayer</button><button type="button" onClick={onBack} className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-line bg-white px-4 py-2.5 text-xs font-bold text-muted"><ArrowLeft size={14}/>Retour</button></div></div>;
  if (!report || typeof report !== 'object') return <div className="mx-auto max-w-6xl"><ErrorBanner message="L’API n’a retourné aucun rapport."/><button type="button" onClick={onBack} className="mt-4 rounded-xl border border-line bg-white px-4 py-2.5 text-xs font-semibold text-muted">Retour</button></div>;

  const level = typeof report.niveau_risque_global === 'string' ? report.niveau_risque_global.toUpperCase() : null;
  const risk = riskStyles[level];
  const clauses = Array.isArray(report.top_clauses) ? report.top_clauses : [];
  const limitations = Array.isArray(report.limites) ? report.limites : [];
  const percentage = Number.isFinite(Number(report.pourcentage_prioritaires)) ? Number(report.pourcentage_prioritaires) : null;
  const demoMode = report.mode === 'demo';
  const effectiveCpId = report.cp_id ?? cpId;

  return <div className="report-print fade mx-auto max-w-6xl">
    <header className="print-only print-cover"><div className="print-brand"><span className="print-mark">E</span><span>ETICS <small>CONTRACT INTELLIGENCE SUITE</small></span><span className="print-document-type">RAPPORT D’ANALYSE</span></div><h1>Analyse contractuelle</h1><p className="print-subtitle">Synthèse des indicateurs et clauses prioritaires renvoyés par l’API.</p><div className="print-meta"><div><span>Référence rapport</span><strong>{rapportId}</strong></div><div><span>Référence CP</span><strong>{effectiveCpId || 'Non renseignée'}</strong></div><div><span>Niveau de risque</span><strong>{risk?.label ?? 'Non déterminé'}</strong></div></div></header>
    <div className="print-hidden mb-5 flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[.14em] text-primary">Étape 03 · Résultats{demoMode && <Badge tone="warning">Données de démonstration</Badge>}</div><div className="flex gap-2"><button type="button" onClick={onBack} className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-line bg-white px-3.5 py-2 text-[10px] font-bold text-muted transition hover:bg-surface-warm"><ArrowLeft size={14}/>Retour</button><button type="button" onClick={() => window.print()} className="btn-primary inline-flex min-h-10 items-center gap-2 rounded-xl px-3.5 py-2 text-[10px] font-bold"><Download size={14}/>Exporter en PDF</button></div></div>
    {demoMode && <div className="print-hidden mb-5 rounded-xl border border-warning-line bg-warning-soft px-4 py-3 text-[10px] leading-5 text-warning"><strong>Rapport de démonstration.</strong> Les résultats affichés sont calculés sur des clauses locales d’exemple et ne proviennent pas du PDF déposé.</div>}
    <h2 className="print-only print-section-title">Synthèse du rapport</h2>

    {(report.assureur || report.synthese) && (
      <section className="glass mb-5 rounded-2xl p-4 sm:p-5">
        {report.assureur && (
          <div className="mb-2 flex flex-wrap items-center gap-2 text-xs font-bold text-brand">
            <span>{report.assureur}</span>
            {report.produit && <span className="text-muted">· {report.produit}</span>}
            {report.reference_cg && <Badge tone="neutral">CG {report.reference_cg}</Badge>}
            {report.version_cg && <Badge tone="neutral">v{report.version_cg}</Badge>}
          </div>
        )}
        {report.synthese && <p className="text-xs leading-5 text-ink">{report.synthese}</p>}
      </section>
    )}

    <section aria-label="Synthèse du rapport" className="report-summary mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <article className="glass flex items-center gap-4 rounded-2xl p-4"><ScoreGauge value={report.score_moyen_clauses} reduceMotion={reduceMotion}/><div><div className="text-[10px] text-muted">Score moyen</div><div className="mt-1 font-display text-lg font-bold text-brand">{formatNumber(report.score_moyen_clauses)} <span className="text-xs font-medium text-muted">/ 6</span></div></div></article>
      <Metric title="Niveau global" value={risk?.label ?? 'Non disponible'} Icon={ShieldCheck} tone={risk?.tone ?? 'unknown'}/>
      <Metric title="Clauses prioritaires" value={report.nb_clauses_prioritaires ?? '—'} Icon={AlertTriangle} tone="warning"/>
      <Metric title="Part prioritaire" value={percentage === null ? '—' : `${formatNumber(percentage)} %`} Icon={FileText} tone="brand"/>
    </section>
    <div className="mb-6 flex flex-wrap gap-2 text-[10px] text-muted"><span className="rounded-lg border border-line bg-white px-3 py-2">{report.nb_clauses_totales ?? '—'} clauses applicables évaluées</span><span className="rounded-lg border border-line bg-white px-3 py-2">{clauses.length} clause(s) détaillée(s)</span><span className="rounded-lg border border-line bg-white px-3 py-2">Rapport #{rapportId}</span></div>

    <section className="mb-8"><div className="mb-4 flex flex-wrap items-end justify-between gap-2"><div><div className="mb-1 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[.14em] text-primary"><AlertTriangle size={13}/>À examiner</div><h2 className="font-display text-xl font-bold text-brand">Clauses prioritaires & analysées</h2></div><p className="text-[10px] text-muted">Score calculé sur les critères T01 à T06 (OUI = signal détecté).</p></div>
      <div className="report-clauses space-y-3">{clauses.length ? clauses.map((clause,index)=><ClauseAccordion key={clause.id_clause ?? `${clause.page}-${index}`} clause={clause} index={index} reduceMotion={reduceMotion}/>) : <div className="glass rounded-2xl px-5 py-9 text-center"><ShieldCheck size={24} className="mx-auto text-muted"/><h3 className="mt-3 text-sm font-bold text-ink">Aucune clause prioritaire détectée</h3><p className="mt-1 text-xs text-muted">Le rapport ne signale aucune clause prioritaire sur ce contrat.</p></div>}</div>
    </section>

    <section className="screen-only mb-7"><div className="mb-4"><div className="text-[10px] font-bold uppercase tracking-[.14em] text-primary">Données & accompagnement</div><h2 className="mt-1 font-display text-xl font-bold text-brand">Vue analytique et assistant</h2><p className="mt-1 text-xs text-muted">Interrogez directement les clauses de votre contrat ou explorez les indicateurs agrégés.</p></div><div className="grid items-start gap-5 2xl:grid-cols-[minmax(0,1.15fr)_minmax(320px,.85fr)]"><DashboardBI cpId={effectiveCpId}/><ChatPanel cpId={effectiveCpId} rapportId={rapportId}/></div></section>

    <section className="report-limitations rounded-2xl border border-line bg-white p-5 sm:p-6"><div className="mb-3 flex items-center gap-2 text-sm font-bold text-ink"><AlertTriangle size={17} className="text-warning"/>Limites & avertissements</div>{limitations.length ? <ul className="space-y-2">{limitations.map((item,index)=><li key={`${index}-${item}`} className="flex gap-2 text-[11px] leading-5 text-muted"><span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-warning"/>{item}</li>)}</ul> : <p className="text-xs text-muted">L’API n’a fourni aucune limite pour ce rapport.</p>}<p className="mt-4 border-t border-line pt-4 text-xs font-bold text-brand">{legalNotice}</p></section>
  </div>;
}

function ClauseAccordion({ clause,index,reduceMotion }) {
  const criteres = Array.isArray(clause.criteres) ? clause.criteres : [];
  const ouiCriteres = criteres.filter(c => String(c.resultat || '').toUpperCase() === 'OUI');
  const page = clause.page ?? clause.page_debut;
  return <motion.details initial={reduceMotion ? false : { opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: reduceMotion ? 0 : .2, delay: reduceMotion ? 0 : Math.min(index * .04,.16) }} className="report-clause glass group rounded-2xl">
    <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 p-4 sm:p-5 [&::-webkit-details-marker]:hidden">
      <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-warning-soft text-warning"><AlertTriangle size={16}/></span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-xs font-bold text-ink">{clause.categorie ?? clause.theme ?? 'Catégorie non précisée'}</span>
        <span className="mt-1 block text-[10px] text-muted">{clause.reference ?? clause.id_clause ?? 'Référence non fournie'}</span>
      </span>
      <Badge tone={clause.prioritaire === false ? 'neutral' : 'warning'}>{clause.prioritaire === false ? 'Analysée' : 'Prioritaire'}</Badge>
      {clause.statut_selection && <Badge tone="neutral">{clause.statut_selection}</Badge>}
      {clause.score != null && <Badge tone="primary">Score {clause.score} / 6</Badge>}
      <span className="inline-flex items-center gap-1 text-[10px] text-muted"><FileText size={13}/>{page != null ? `Page ${page}` : 'Page non fournie'}</span>
      <ChevronDown size={15} className="ml-1 shrink-0 text-muted transition-transform group-open:rotate-180"/>
    </summary>
    <div className="border-t border-line px-4 pb-5 pt-4 sm:px-5">
      <div className="mb-2 text-[9px] font-bold uppercase tracking-[.13em] text-muted">Extrait du contrat</div>
      <blockquote className="report-excerpt border-l-2 border-primary pl-4 text-xs leading-6 text-ink">{clause.extrait ?? clause.texte ?? 'Aucun extrait fourni.'}</blockquote>
      <div className="report-explanation mt-4 rounded-xl border border-line bg-surface-warm p-4">
        <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold text-brand"><Sparkles size={13}/>Explication</div>
        {ouiCriteres.length > 0 ? (
          <div className="space-y-1.5 pt-1">
            {ouiCriteres.map(crit => (
              <div key={crit.code} className="text-[10px] leading-4 text-ink">
                <strong className="text-brand">{crit.code}</strong> : {crit.justification || 'Signal détecté'}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-[11px] leading-5 text-muted">{clause.explication ?? 'Aucune explication fournie.'}</p>
        )}
      </div>
    </div>
  </motion.details>;
}

function ScoreGauge({ value,reduceMotion }) { const radius=23;const circumference=2*Math.PI*radius;const score=Math.max(0,Math.min(6,Number(value)||0));return <div className="relative grid h-16 w-16 shrink-0 place-items-center" aria-label={`Score moyen ${formatNumber(value)} sur 6`}><svg className="absolute inset-0 -rotate-90" viewBox="0 0 56 56" aria-hidden="true"><circle cx="28" cy="28" r={radius} fill="none" stroke="#E9DFD7" strokeWidth="4"/><motion.circle cx="28" cy="28" r={radius} fill="none" stroke="#8C0DCE" strokeWidth="4" strokeLinecap="round" strokeDasharray={circumference} initial={reduceMotion ? false : {strokeDashoffset:circumference}} animate={{strokeDashoffset:circumference*(1-score/6)}} transition={{duration:reduceMotion?0:.7,ease:'easeOut'}}/></svg><span className="font-display text-sm font-extrabold text-brand">{formatNumber(value)}</span></div>; }
function Metric({title,value,Icon,tone}) { const style=tone==='success'?'bg-success-soft text-success':tone==='warning'?'bg-warning-soft text-warning':tone==='danger'?'bg-critical-soft text-critical':tone==='unknown'?'bg-unknown-soft text-unknown':'bg-brand-soft text-brand';return <article className="glass flex items-center gap-3 rounded-2xl p-4"><span className={`grid h-10 w-10 shrink-0 place-items-center rounded-xl ${style}`}><Icon size={18}/></span><div className="min-w-0"><div className="text-[10px] text-muted">{title}</div><div className="mt-1 truncate text-sm font-bold text-ink">{value}</div></div></article>; }
function formatNumber(value) { if(value == null || value === '') return '—';const number=Number(value);return Number.isFinite(number)?new Intl.NumberFormat('fr-FR',{maximumFractionDigits:2}).format(number):'—'; }
