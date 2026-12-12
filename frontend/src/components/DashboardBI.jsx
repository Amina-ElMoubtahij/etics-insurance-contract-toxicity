import { useEffect, useMemo, useState } from 'react';
import { useReducedMotion } from 'framer-motion';
import { Activity, BarChart3, Database, PieChart as PieIcon, RefreshCw, SlidersHorizontal } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { getAnalytics } from '../api/client.js';
import { ErrorBanner } from './ErrorBanner.jsx';
import { PageHeader } from './PageHeader.jsx';

const criteriaOrder = ['T01', 'T02', 'T03', 'T04', 'T05', 'T06'];
const criteriaLabels = { T01: 'Transparence', T02: 'Équité', T03: 'Abusif', T04: 'Vulnérabilité', T05: 'Données', T06: 'Discrimination' };
const chartColors = ['#330072', '#8C0DCE', '#EC5F0A', '#F3B33E', '#766D7C', '#BBA3CC'];
const tooltipStyle = { background: '#FFFFFF', border: '1px solid #E9DFD7', borderRadius: 12, color: '#251B30', fontSize: 11, boxShadow: '0 12px 30px rgba(51,0,114,.09)' };

function numeric(row, key) {
  const value = Number(row?.[key]);
  return Number.isFinite(value) ? value : null;
}

function rowsFor(data, key) { return Array.isArray(data?.[key]) ? data[key] : []; }

export function DashboardBI({ cpId }) {
  const [assureur, setAssureur] = useState('Tous');
  const [produit, setProduit] = useState('Tous');
  const [analytics, setAnalytics] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const reduceMotion = useReducedMotion();

  useEffect(() => {
    let active = true;
    setIsLoading(true);
    setError('');
    getAnalytics({ assureur, produit }).then(result => {
      if (!active) return;
      setAnalytics(result);
      setIsLoading(false);
    }).catch(reason => {
      if (!active) return;
      setAnalytics(null);
      setError(reason?.message || 'Impossible de charger les statistiques.');
      setIsLoading(false);
    });
    return () => { active = false; };
  }, [reload, assureur, produit]);

  const insurers = useMemo(() => {
    const fromApi = Array.isArray(analytics?.assureurs_disponibles) ? analytics.assureurs_disponibles : [];
    const fromRows = rowsFor(analytics, 'clauses_par_assureur').map(r => r.assureur).filter(Boolean);
    return ['Tous', ...new Set([...fromApi, ...fromRows])];
  }, [analytics]);

  const products = useMemo(() => {
    const fromApi = Array.isArray(analytics?.produits_disponibles) ? analytics.produits_disponibles : [];
    const fromRows = rowsFor(analytics, 'clauses_par_assureur').map(r => r.produit).filter(Boolean);
    return ['Tous', ...new Set([...fromApi, ...fromRows])];
  }, [analytics]);

  const chartData = useMemo(() => {
    if (!analytics) return { insurers: [], criteria: [], themes: [], invalid: false };
    const matchesInsurerRow = row => (assureur === 'Tous' || !row.assureur || row.assureur === assureur)
      && (produit === 'Tous' || !row.produit || row.produit === produit || row.theme === produit);

    const insurerRows = rowsFor(analytics, 'clauses_par_assureur').filter(matchesInsurerRow);
    const criterionRows = rowsFor(analytics, 'signaux_par_critere').filter(matchesInsurerRow);
    const themeRows = rowsFor(analytics, 'anomalies_par_theme').filter(matchesInsurerRow);
    let invalid = false;

    const insurerMap = new Map();
    insurerRows.forEach(row => {
      const priority = numeric(row, 'prioritaires');
      const total = numeric(row, 'total');
      if (!row.assureur || priority === null || total === null) { invalid = true; return; }
      const aggregate = insurerMap.get(row.assureur) ?? { assureur: row.assureur, prioritaires: 0, total: 0 };
      aggregate.prioritaires += priority;
      aggregate.total += total;
      insurerMap.set(row.assureur, aggregate);
    });
    const insurersData = [...insurerMap.values()].map(row => ({ ...row, proportion: row.total ? Math.round(1000 * row.prioritaires / row.total) / 10 : 0 }));

    const criterionMap = new Map();
    criterionRows.forEach(row => {
      const count = numeric(row, 'oui');
      if (!row.critere || count === null) { invalid = true; return; }
      const aggregate = criterionMap.get(row.critere) ?? { critere: row.critere, label: row.label ?? criteriaLabels[row.critere] ?? row.critere, oui: 0 };
      aggregate.oui += count;
      criterionMap.set(row.critere, aggregate);
    });
    const criteriaData = [...criterionMap.values()].sort((a, b) => criteriaOrder.indexOf(a.critere) - criteriaOrder.indexOf(b.critere));

    const themeMap = new Map();
    themeRows.forEach(row => {
      const theme = row.theme ?? row.produit;
      const count = numeric(row, 'anomalies');
      if (!theme || count === null) { invalid = true; return; }
      themeMap.set(theme, (themeMap.get(theme) ?? 0) + count);
    });
    return { insurers: insurersData, criteria: criteriaData, themes: [...themeMap].map(([theme, anomalies]) => ({ theme, anomalies })), invalid };
  }, [analytics, assureur, produit]);

  const demoMode = analytics?.mode === 'demo';
  const hasRows = chartData.insurers.length || chartData.criteria.length || chartData.themes.length;
  return <div className="fade mx-auto max-w-[1400px]">
    <PageHeader eyebrow="Pilotage · Oracle Analytics" title="Les signaux, à l’échelle." description={cpId ? `Vue agrégée Oracle · dossier courant #${cpId}` : 'Indicateurs calculés en SQL sur Oracle (sql/analytics/).'}>
      <button type="button" onClick={() => setReload(value => value + 1)} disabled={isLoading} className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-line bg-white px-3.5 py-2 text-[11px] font-bold text-brand transition hover:bg-brand-soft disabled:cursor-wait disabled:opacity-50"><RefreshCw size={14} className={isLoading ? 'animate-spin' : ''}/>Actualiser</button>
    </PageHeader>

    <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-white px-4 py-3"><div className="flex items-center gap-2 text-xs font-bold text-ink"><SlidersHorizontal size={15} className="text-primary"/>Filtrer les données</div><div className="flex w-full flex-wrap gap-2 sm:w-auto"><label className="flex flex-1 items-center gap-2 text-[10px] font-semibold text-muted sm:flex-none">Assureur<select value={assureur} onChange={event => setAssureur(event.target.value)} className="h-9 min-w-28 rounded-lg border border-line bg-surface-warm px-2.5 text-[11px] text-ink outline-none focus:border-primary">{insurers.map(value => <option key={value}>{value}</option>)}</select></label><label className="flex flex-1 items-center gap-2 text-[10px] font-semibold text-muted sm:flex-none">Produit<select value={produit} onChange={event => setProduit(event.target.value)} className="h-9 min-w-32 rounded-lg border border-line bg-surface-warm px-2.5 text-[11px] text-ink outline-none focus:border-primary">{products.map(value => <option key={value}>{value}</option>)}</select></label></div></div>
    {demoMode && <div className="mb-5 flex items-start gap-3 rounded-xl border border-warning-line bg-warning-soft px-4 py-3 text-warning"><Database size={16} className="mt-0.5 shrink-0"/><p className="text-[10px] leading-5"><strong>Données de démonstration.</strong> Les graphiques reflètent le jeu statique retourné par l’API, pas les contrats réellement déposés.</p></div>}
    {error && <ErrorBanner message={error} className="mb-5"/>}
    {isLoading ? <div className="glass flex min-h-64 items-center justify-center gap-3 rounded-2xl" role="status"><span className="h-5 w-5 animate-spin rounded-full border-2 border-primary/20 border-t-primary"/><span className="text-xs font-medium text-muted">Chargement des agrégats…</span></div> : chartData.invalid ? <div className="glass rounded-2xl p-8 text-center text-xs text-muted">Le format des statistiques reçues est incomplet; les graphiques ne sont pas calculés.</div> : !hasRows ? <div className="glass rounded-2xl p-8 text-center"><Activity size={22} className="mx-auto text-muted"/><h2 className="mt-3 text-sm font-bold text-ink">Aucune donnée analytique disponible</h2><p className="mt-1 text-xs text-muted">Aucune clause analysée en base Oracle pour les filtres sélectionnés.</p></div> : <>
      <div className="mb-4 grid gap-3 sm:grid-cols-3"><SummaryMetric label="Clauses prioritaires" value={chartData.insurers.reduce((sum, row) => sum + row.prioritaires, 0)} tone="warning"/><SummaryMetric label="Clauses analysées" value={chartData.insurers.reduce((sum, row) => sum + row.total, 0)} tone="brand"/><SummaryMetric label="Signaux positifs T01–T06" value={chartData.criteria.reduce((sum, row) => sum + row.oui, 0)} tone="primary"/></div>
      <div className="grid gap-4 2xl:grid-cols-2">
        <ChartCard icon={<BarChart3 size={16}/>} title="Clauses prioritaires par assureur" subtitle="Part des clauses prioritaires parmi les clauses analysées"><div className="h-[260px]"><ResponsiveContainer width="100%" height="100%"><BarChart data={chartData.insurers} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}><CartesianGrid stroke="#E9DFD7" vertical={false}/><XAxis dataKey="assureur" tick={{ fill: '#766D7C', fontSize: 10 }} axisLine={false} tickLine={false}/><YAxis unit="%" tick={{ fill: '#766D7C', fontSize: 10 }} axisLine={false} tickLine={false}/><Tooltip contentStyle={tooltipStyle} formatter={value => [`${value}%`, 'Prioritaires']}/><Bar dataKey="proportion" fill="#8C0DCE" radius={[6,6,0,0]} maxBarSize={42} isAnimationActive={!reduceMotion}/></BarChart></ResponsiveContainer></div></ChartCard>
        <ChartCard icon={<Activity size={16}/>} title="Signaux par critère T01–T06" subtitle="Nombre de réponses OUI sur les dernières analyses"><div className="h-[260px]"><ResponsiveContainer width="100%" height="100%"><BarChart data={chartData.criteria} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}><CartesianGrid stroke="#E9DFD7" vertical={false}/><XAxis dataKey="critere" tickFormatter={key => key} interval={0} tick={{ fill: '#766D7C', fontSize: 9 }} axisLine={false} tickLine={false}/><YAxis allowDecimals={false} tick={{ fill: '#766D7C', fontSize: 10 }} axisLine={false} tickLine={false}/><Tooltip contentStyle={tooltipStyle} labelFormatter={key => `${key} · ${criteriaLabels[key] ?? ''}`}/><Bar dataKey="oui" name="Réponses OUI" fill="#330072" radius={[6,6,0,0]} maxBarSize={34} isAnimationActive={!reduceMotion}/></BarChart></ResponsiveContainer></div><div className="mt-2 flex flex-wrap gap-1.5">{criteriaOrder.map(code=><span key={code} className="rounded-md bg-brand-soft px-2 py-1 text-[9px] text-brand">{code} · {criteriaLabels[code]}</span>)}</div></ChartCard>
        <ChartCard icon={<PieIcon size={16}/>} title="Clauses prioritaires par thème" subtitle="Répartition par thème contractuel"><div className="flex min-h-[260px] flex-wrap items-center justify-center gap-4"><div className="h-[230px] w-[230px] max-w-full"><ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={chartData.themes} dataKey="anomalies" nameKey="theme" innerRadius={62} outerRadius={94} paddingAngle={3} stroke="#fff" strokeWidth={3} isAnimationActive={!reduceMotion}>{chartData.themes.map((entry,index)=><Cell key={entry.theme} fill={chartColors[index % chartColors.length]}/>)}</Pie><Tooltip contentStyle={tooltipStyle}/></PieChart></ResponsiveContainer></div><div className="min-w-[160px] space-y-3">{chartData.themes.map((entry,index)=><div key={entry.theme} className="flex items-center gap-2 text-[11px] text-muted"><span className="h-2.5 w-2.5 rounded-full" style={{background:chartColors[index % chartColors.length]}}/>{entry.theme}<strong className="ml-auto pl-4 text-ink">{entry.anomalies}</strong></div>)}</div></div></ChartCard>
      </div>
    </>}
  </div>;
}

function ChartCard({ icon,title,subtitle,children }) { return <article className="glass min-w-0 rounded-2xl p-4 sm:p-5"><div className="mb-4 flex items-start gap-3"><span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-brand-soft text-brand">{icon}</span><div><h2 className="text-xs font-bold text-ink">{title}</h2><p className="mt-1 text-[10px] leading-4 text-muted">{subtitle}</p></div></div>{children}</article>; }
function SummaryMetric({ label,value,tone }) { const classes = tone === 'warning' ? 'bg-warning-soft text-warning' : tone === 'primary' ? 'bg-primary-soft text-primary' : 'bg-brand-soft text-brand'; return <article className="glass rounded-2xl p-4"><div className="flex items-center justify-between gap-3"><div className="text-[10px] font-medium text-muted">{label}</div><span className={`grid h-8 w-8 place-items-center rounded-lg ${classes}`}><Activity size={15}/></span></div><div className="mt-2 font-display text-2xl font-bold tracking-tight text-brand">{value}</div></article>; }
