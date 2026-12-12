import { BarChart3, FileSearch, FileUp, House, ShieldCheck, Sparkles } from 'lucide-react';
import { Navbar } from './Navbar.jsx';

const items = [
  { id: 'overview', label: 'Vue d’ensemble', Icon: House },
  { id: 'upload', label: 'Nouveau contrat', Icon: FileUp },
  { id: 'report', label: 'Rapport', Icon: FileSearch },
  { id: 'dashboard', label: 'Analytics', Icon: BarChart3 },
];

export function AppShell({ screen, onNavigate, canOpenReport = false, cpLabel, demoMode = false, children }) {
  const active = screen === 'matching' ? 'upload' : screen;

  function navItem({ id, label, Icon }, compact = false) {
    const selected = active === id;
    const disabled = id === 'report' && !canOpenReport;
    return <button key={id} type="button" onClick={() => onNavigate(id)} disabled={disabled} aria-current={selected ? 'page' : undefined} aria-label={compact ? label : undefined}
      className={`group flex min-w-0 items-center gap-3 rounded-xl text-left transition duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${compact ? 'flex-col justify-center gap-1 px-1 py-2 text-[9px]' : 'w-full px-3 py-3 text-xs font-semibold'} ${selected ? 'bg-white text-brand shadow-soft ring-1 ring-line' : 'text-white/70 hover:bg-white/10 hover:text-white'}`}>
      <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg transition ${selected ? 'bg-brand-soft text-brand' : 'bg-white/5 text-white/65 group-hover:text-white'}`}><Icon size={17} strokeWidth={1.8}/></span><span className={compact ? 'max-w-full truncate' : 'truncate'}>{label}</span>
    </button>;
  }

  return <div id="top" className="min-h-screen bg-canvas text-ink">
    <aside className="fixed inset-y-0 left-0 z-40 hidden w-[258px] flex-col bg-brand px-4 py-5 text-white lg:flex">
      <a href="#top" className="mb-9 flex items-center gap-3 rounded-xl px-2 py-1" aria-label="ETICS, revenir à la vue d’ensemble">
        <span className="grid h-11 w-11 place-items-center rounded-2xl bg-white text-brand shadow-card"><Sparkles size={21}/></span>
        <span><span className="block font-display text-lg font-extrabold tracking-[.12em]">ETICS</span><span className="mt-0.5 block text-[9px] font-medium tracking-[.16em] text-white/55">CONTRACT INTELLIGENCE</span></span>
      </a>
      <div className="mb-3 px-3 text-[9px] font-bold uppercase tracking-[.18em] text-white/45">Espace de travail</div>
      <nav aria-label="Navigation principale" className="space-y-1.5">{items.map(item => navItem(item))}</nav>
      <div className="mt-8 px-3 text-[9px] font-bold uppercase tracking-[.18em] text-white/45">Dossier courant</div>
      <div className="mt-3 flex items-start gap-3 rounded-xl border border-white/10 bg-white/[.06] p-3"><span className="mt-0.5 text-white/70"><ShieldCheck size={16}/></span><div className="min-w-0"><div className="text-[10px] font-semibold text-white/85">{cpLabel ? 'Contrat importé' : 'Aucun contrat actif'}</div><div className="mt-1 truncate text-[10px] leading-4 text-white/50">{cpLabel || 'Déposez un CP pour démarrer une analyse.'}</div></div></div>
      {demoMode && <>
        <div className="mt-auto rounded-2xl border border-white/10 bg-white/[.06] p-4"><div className="mb-2 flex items-center gap-2 text-xs font-semibold"><span className="grid h-6 w-6 place-items-center rounded-lg bg-white/10 text-gold"><Sparkles size={13}/></span>Transparence ETICS</div><p className="text-[10px] leading-4 text-white/55">Les réponses API marquées « Démo » utilisent des données simulées et non le contenu réel du document.</p></div>
        <div className="mt-4 px-3 text-[9px] text-white/35">Interface de démonstration</div>
      </>}
    </aside>

    <div className="min-h-screen lg:pl-[258px]"><Navbar screen={screen}/>
      <div className="workspace-crumb flex h-11 items-center gap-2 border-b border-line/80 px-4 text-[10px] text-muted sm:px-7 lg:px-9"><span className="font-semibold text-brand">ETICS</span><span aria-hidden="true">/</span><span>{items.find(item => item.id === active)?.label ?? 'Vue d’ensemble'}</span></div>
      <main id="main-content" className="mx-auto w-full max-w-[1600px] px-4 py-6 pb-28 sm:px-7 sm:py-8 lg:px-9 lg:pb-12">{children}</main>
    </div>

    <nav aria-label="Navigation mobile" className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 gap-1 border-t border-line bg-white/95 px-2 pb-[max(.4rem,env(safe-area-inset-bottom))] pt-2 shadow-popover backdrop-blur-xl lg:hidden">{items.map(item => navItem(item, true))}</nav>
  </div>;
}
