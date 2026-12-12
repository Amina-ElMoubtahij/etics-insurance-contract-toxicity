import { useEffect, useMemo, useRef, useState } from 'react';
import { useReducedMotion } from 'framer-motion';
import { ArrowRight, BarChart3, FileCheck2, FileSearch, FileUp, History, ShieldAlert, ShieldCheck, Sparkles } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { getAnalytics, getReports } from '../api/client.js';
import { Badge } from './Badge.jsx';
import { PageHeader } from './PageHeader.jsx';

const riskTones = {
  FAIBLE: { tone: 'success', label: 'Risque faible' },
  MODERE: { tone: 'warning', label: 'Risque modéré' },
  ELEVE: { tone: 'danger', label: 'Risque élevé' },
};

function formatReportDate(isoValue) {
  if (!isoValue) return 'Date inconnue';
  const parsed = new Date(isoValue);
  if (Number.isNaN(parsed.getTime())) return String(isoValue);
  return new Intl.DateTimeFormat('fr-FR', { dateStyle: 'medium', timeStyle: 'short' }).format(parsed);
}

export function HomeOverview({ cp, rapportId, onNavigate, onOpenReport, onModeDetected }) {
  const hasContract = Boolean(cp?.cp_id);
  const [analytics, setAnalytics] = useState(null);
  const [analyticsError, setAnalyticsError] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [reports, setReports] = useState([]);
  const [reportsLoading, setReportsLoading] = useState(true);
  const [reportsError, setReportsError] = useState('');
  const reduceMotion = useReducedMotion();
  const onModeDetectedRef = useRef(onModeDetected);
  onModeDetectedRef.current = onModeDetected;

  useEffect(() => {
    let active = true;
    getAnalytics()
      .then(data => {
        if (!active) return;
        setAnalytics(data);
        setIsLoading(false);
        onModeDetectedRef.current?.(data?.mode === 'demo');
      })
      .catch(error => {
        if (!active) return;
        setAnalyticsError(error?.message || 'Indicateurs indisponibles.');
        setIsLoading(false);
      });

    getReports(50)
      .then(list => {
        if (!active) return;
        setReports(Array.isArray(list) ? list : []);
        setReportsLoading(false);
      })
      .catch(error => {
        if (!active) return;
        setReportsError(error?.message || 'Historique des rapports indisponible.');
        setReportsLoading(false);
      });

    return () => { active = false; };
  }, []);

  const overviewRows = useMemo(() => {
    const rows = Array.isArray(analytics?.clauses_par_assureur) ? analytics.clauses_par_assureur : [];
    const groups = new Map();
    rows.forEach(row => {
      const prioritaires = Number(row.prioritaires);
      const total = Number(row.total);
      if (!row.assureur || !Number.isFinite(prioritaires) || !Number.isFinite(total)) return;
      const current = groups.get(row.assureur) ?? { assureur: row.assureur, prioritaires: 0, total: 0 };
      current.prioritaires += prioritaires;
      current.total += total;
      groups.set(row.assureur, current);
    });
    return [...groups.values()].map(row => ({ ...row, taux: row.total ? Math.round(1000 * row.prioritaires / row.total) / 10 : 0 }));
  }, [analytics]);

  const demoMode = cp?.mode === 'demo' || analytics?.mode === 'demo';
  const highRiskCount = reports.filter(item => String(item.niveau_risque_global || '').toUpperCase() === 'ELEVE').length;
  const latestRisk = reports[0]?.niveau_risque_global ? String(reports[0].niveau_risque_global).toUpperCase() : null;
  const latestRiskInfo = latestRisk ? (riskTones[latestRisk] ?? { tone: 'neutral', label: latestRisk }) : null;

  const metrics = [
    { label: 'Dossier courant', value: hasContract ? '1' : '0', note: hasContract ? (cp.filename || `CP #${cp.cp_id}`) : 'Aucun contrat importé', Icon: FileCheck2, tone: 'brand' },
    { label: 'Rapport actif', value: rapportId != null ? `#${rapportId}` : '—', note: rapportId != null ? 'Restauré / prêt à consulter' : 'Après sélection des CG', Icon: ShieldCheck, tone: rapportId != null ? 'success' : 'unknown' },
    { label: 'Historique Oracle', value: reportsLoading ? '…' : String(reports.length), note: reports.length ? `${reports.length} rapport(s) enregistré(s)` : 'Aucun rapport enregistré', Icon: History, tone: reports.length ? 'brand' : 'unknown' },
    { label: 'Dernier niveau de risque', value: latestRiskInfo ? latestRiskInfo.label : '—', note: reports.length ? `${highRiskCount} rapport(s) à risque élevé` : 'En attente de rapport', Icon: ShieldAlert, tone: latestRiskInfo ? latestRiskInfo.tone : 'unknown' },
  ];

  return <div className="fade mx-auto max-w-[1400px]">
    <PageHeader eyebrow="Contract intelligence · Espace de travail" title="Vos contrats, mieux compris." description="Analysez les documents disponibles et retrouvez les points d’attention avec une lecture claire des résultats." >
      <Badge tone={demoMode ? 'warning' : 'neutral'} className="mb-1 px-3 py-1.5"><Sparkles size={12}/>{demoMode ? 'Données de démonstration' : 'Espace de travail'}</Badge>
    </PageHeader>

    <section className="relative isolate mb-6 overflow-hidden rounded-3xl bg-brand px-6 py-7 text-white shadow-card sm:px-9 sm:py-9">
      <div aria-hidden="true" className="absolute -right-16 -top-24 -z-10 h-72 w-72 rounded-full border-[44px] border-white/[.055]"/><div aria-hidden="true" className="absolute -bottom-32 right-1/3 -z-10 h-64 w-64 rounded-full bg-primary/20 blur-3xl"/>
      <div className="grid items-center gap-8 lg:grid-cols-[1.2fr_.8fr]">
        <div><div className="mb-4 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-3 py-1.5 text-[10px] font-semibold text-white/85"><Sparkles size={13} className="text-gold"/>UNE LECTURE PLUS CLAIRE DES GARANTIES</div><h2 className="max-w-2xl font-display text-2xl font-bold leading-tight tracking-[-.035em] sm:text-4xl">Comprendre l’essentiel de votre contrat, sans perdre le fil.</h2><p className="mt-3 max-w-xl text-sm leading-6 text-white/65">Commencez par les Conditions Particulières. L’interface vous accompagne ensuite dans l’association des Conditions Générales et la lecture du rapport.</p><button type="button" onClick={() => onNavigate('upload')} className="mt-6 inline-flex items-center gap-2 rounded-xl bg-white px-4 py-3 text-xs font-bold text-brand transition hover:bg-gold-soft focus-visible:outline-white"><FileUp size={16}/>Déposer un contrat<ArrowRight size={15}/></button></div>
        <div className="grid grid-cols-3 gap-2 sm:gap-3">{[['01','Déposer le CP'],['02','Confirmer la CG'],['03','Lire le rapport']].map(([step,label],index)=><div key={step} className="min-h-28 rounded-2xl border border-white/10 bg-white/[.07] p-3 sm:p-4"><div className={`mb-5 grid h-7 w-7 place-items-center rounded-lg text-[10px] font-bold ${index === 0 ? 'bg-gold text-brand' : 'bg-white/10 text-white/65'}`}>{step}</div><div className="text-[10px] font-semibold leading-4 text-white/80 sm:text-xs">{label}</div></div>)}</div>
      </div>
    </section>

    <section aria-label="État du dossier" className="mb-7 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{metrics.map(({label,value,note,Icon,tone})=><article key={label} className="glass rounded-2xl p-4 sm:p-5"><div className="flex items-start justify-between gap-2"><div className="text-[11px] font-medium text-muted">{label}</div><span className={`grid h-9 w-9 place-items-center rounded-xl ${tone === 'success' ? 'bg-success-soft text-success' : tone === 'danger' ? 'bg-critical-soft text-critical' : tone === 'warning' ? 'bg-warning-soft text-warning' : tone === 'unknown' ? 'bg-unknown-soft text-unknown' : 'bg-brand-soft text-brand'}`}><Icon size={17}/></span></div><div className="mt-3 font-display text-2xl font-bold tracking-tight text-brand">{value}</div><div className="mt-1 truncate text-[10px] text-muted" title={note}>{note}</div></article>)}</section>

    <div className="grid items-start gap-5 xl:grid-cols-[1.15fr_.85fr]">
      <section className="glass min-w-0 rounded-2xl p-5 sm:p-6">
        <div className="mb-4 flex items-center justify-between gap-3">
          <div>
            <div className="mb-1 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[.14em] text-primary"><History size={13}/>Activité récente · Historique</div>
            <h2 className="font-display text-lg font-bold text-brand">Rapports enregistrés</h2>
          </div>
          <Badge tone={reports.length ? 'brand' : 'neutral'}>{reportsLoading ? 'Chargement…' : `${reports.length} rapport(s)`}</Badge>
        </div>

        {rapportId != null && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary/20 bg-primary-soft/40 p-3.5">
            <div className="flex min-w-0 items-center gap-3">
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-white text-primary shadow-soft"><FileCheck2 size={17}/></span>
              <div className="min-w-0">
                <div className="truncate text-xs font-bold text-ink">{cp?.filename || `Rapport #${rapportId}`}</div>
                <div className="mt-0.5 text-[10px] text-muted">Dossier courant · Rapport #{rapportId}{cp?.cp_id != null ? ` · CP #${cp.cp_id}` : ''}</div>
              </div>
            </div>
            <button type="button" onClick={() => onNavigate('report')} className="btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-[10px] font-bold">
              Reprendre le rapport<ArrowRight size={13}/>
            </button>
          </div>
        )}

        {reportsLoading ? (
          <div className="flex h-36 items-center justify-center gap-2 text-xs text-muted">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-primary/20 border-t-primary"/>Chargement de l’historique Oracle…
          </div>
        ) : reportsError ? (
          <div className="rounded-xl border border-warning-line bg-warning-soft px-4 py-4 text-xs text-warning">{reportsError}</div>
        ) : reports.length > 0 ? (
          <div className="max-h-[360px] space-y-2.5 overflow-y-auto pr-1">
            {reports.map(item => {
              const level = String(item.niveau_risque_global || '').toUpperCase();
              const badgeInfo = riskTones[level] ?? { tone: 'neutral', label: level || 'Non évalué' };
              const isCurrent = rapportId != null && String(item.id_rapport) === String(rapportId);
              return (
                <button
                  key={item.id_rapport}
                  type="button"
                  onClick={() => onOpenReport?.(item)}
                  className={`group flex w-full flex-wrap items-center justify-between gap-3 rounded-xl border p-3.5 text-left transition ${
                    isCurrent
                      ? 'border-primary/40 bg-primary-soft/30'
                      : 'border-line bg-surface-warm hover:border-primary/35 hover:bg-white'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-xs font-bold text-ink">{item.assureur || 'Assureur inconnu'}</span>
                      {item.produit && <span className="truncate text-[11px] font-medium text-muted">· {item.produit}</span>}
                      {isCurrent && <Badge tone="primary">Ouvert</Badge>}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[10px] text-muted">
                      <span>Rapport #{item.id_rapport}</span>
                      {item.reference_cg && <span>· CG {item.reference_cg}</span>}
                      <span>· {item.nb_clauses_prioritaires ?? 0} prioritaire(s)</span>
                      <span>· {formatReportDate(item.date_generation)}</span>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2.5">
                    <Badge tone={badgeInfo.tone}>{badgeInfo.label}</Badge>
                    <span className="inline-flex items-center gap-1 text-[10px] font-bold text-brand group-hover:text-primary">
                      Ouvrir<ArrowRight size={13}/>
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-line bg-surface-warm px-5 py-8 text-center">
            <div className="mx-auto grid h-11 w-11 place-items-center rounded-2xl bg-brand-soft text-brand"><FileSearchIcon/></div>
            <h3 className="mt-3 text-sm font-semibold text-ink">Aucun rapport enregistré</h3>
            <p className="mx-auto mt-1 max-w-sm text-xs leading-5 text-muted">Déposez un premier contrat (CP puis CG) pour générer un rapport et le retrouver ici à tout moment.</p>
            <button type="button" onClick={() => onNavigate('upload')} className="mt-4 inline-flex items-center gap-2 text-xs font-bold text-primary hover:text-brand">
              <FileUp size={14}/>Importer un premier contrat<ArrowRight size={14}/>
            </button>
          </div>
        )}

        {demoMode && <div className="mt-4 flex items-start gap-3 rounded-xl bg-gold-soft p-3.5"><span className="mt-0.5 text-warning"><Sparkles size={15}/></span><p className="text-[10px] leading-5 text-warning">Les réponses de démonstration sont clairement signalées. Elles ne constituent pas une analyse du contenu réel des contrats.</p></div>}
      </section>

      <section className="glass min-w-0 rounded-2xl p-5 sm:p-6"><div className="mb-3 flex flex-wrap items-center justify-between gap-2"><div><div className="mb-1 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[.14em] text-primary"><BarChart3 size={13}/>Pilotage</div><h2 className="font-display text-lg font-bold text-brand">Clauses prioritaires</h2></div><button type="button" onClick={() => onNavigate('dashboard')} className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-2 text-[10px] font-bold text-brand transition hover:bg-brand-soft">Ouvrir les analytics<ArrowRight size={13}/></button></div><div className="mb-3 flex items-center justify-between gap-2"><p className="text-[10px] text-muted">Part parmi les clauses évaluées</p>{analytics?.mode === 'demo' && <Badge tone="warning">Démo</Badge>}</div>{isLoading ? <div className="flex h-40 items-center justify-center gap-2 text-[10px] text-muted"><span className="h-4 w-4 animate-spin rounded-full border-2 border-primary/20 border-t-primary"/>Chargement des agrégats…</div> : analyticsError ? <p className="flex h-40 items-center justify-center text-center text-[10px] text-muted">{analyticsError}</p> : overviewRows.length ? <div className="h-44" role="img" aria-label="Part des clauses prioritaires par assureur"><ResponsiveContainer width="100%" height="100%"><BarChart data={overviewRows} margin={{top:8,right:8,left:-22,bottom:0}}><CartesianGrid stroke="#E9DFD7" vertical={false}/><XAxis dataKey="assureur" tick={{fill:'#766D7C',fontSize:9}} axisLine={false} tickLine={false}/><YAxis unit="%" tick={{fill:'#766D7C',fontSize:9}} axisLine={false} tickLine={false}/><Tooltip formatter={value=>[`${value}%`,'Prioritaires']} contentStyle={{background:'#fff',border:'1px solid #E9DFD7',borderRadius:10,fontSize:10}}/><Bar dataKey="taux" fill="#8C0DCE" radius={[5,5,0,0]} isAnimationActive={!reduceMotion}/></BarChart></ResponsiveContainer></div> : <p className="flex h-40 items-center justify-center text-[10px] text-muted">Aucun agrégat disponible.</p>}<p className="mt-2 text-[9px] leading-4 text-muted">{analytics?.mode === 'demo' ? 'Jeu statique de démonstration retourné par l’API; non calculé sur les contrats importés.' : 'Affichage construit à partir des valeurs retournées par l’API.'}</p></section>
    </div>
  </div>;
}

function FileSearchIcon() { return <FileSearch size={18}/>; }
