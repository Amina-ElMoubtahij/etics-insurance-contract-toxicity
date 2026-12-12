import { useRef, useState } from 'react';
import { CheckCircle2, CloudUpload, FileText, LockKeyhole, ShieldCheck, Sparkles } from 'lucide-react';
import { ErrorBanner } from './ErrorBanner.jsx';
import { PageHeader } from './PageHeader.jsx';
import { Badge } from './Badge.jsx';

const maxFileSize = 25 * 1024 * 1024;

export function Step1Depot({ initialFile = null, onSubmit, isLoading }) {
  const inputRef = useRef(null);
  const [file, setFile] = useState(initialFile);
  const [error, setError] = useState('');
  const [dragging, setDragging] = useState(false);

  function selectFile(candidate) {
    if (!candidate) return;
    const hasPdfExtension = candidate.name.toLowerCase().endsWith('.pdf');
    const isPdf = candidate.type === 'application/pdf' || (!candidate.type && hasPdfExtension);
    if (!isPdf) { setFile(null); setError('Seuls les fichiers PDF sont acceptés.'); return; }
    if (candidate.size > maxFileSize) { setFile(null); setError('Le fichier dépasse la limite de 25 Mo. Choisissez un PDF plus léger.'); return; }
    setError('');
    setFile(candidate);
  }

  function submit(event) {
    event.preventDefault();
    if (!file) { setError('Sélectionnez un fichier PDF avant de continuer.'); return; }
    onSubmit(file);
  }

  return <div className="fade mx-auto max-w-6xl">
    <div className="mb-6 flex items-center gap-2 text-[10px] font-semibold text-muted"><span className="rounded-full bg-brand-soft px-3 py-1 text-brand">01 / 03</span><span>Importation</span><div className="ml-auto flex gap-1.5" aria-label="Étape 1 sur 3"><i className="h-1.5 w-8 rounded-full bg-primary"/><i className="h-1.5 w-8 rounded-full bg-line"/><i className="h-1.5 w-8 rounded-full bg-line"/></div></div>
    <PageHeader eyebrow="Démarrer · Conditions particulières" title="Commencez par votre contrat." description="Déposez le document qui récapitule vos garanties, options et informations de police." ><Badge tone="primary"><Sparkles size={12}/>Parcours guidé</Badge></PageHeader>
    <form onSubmit={submit} className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(280px,.65fr)]">
      <section className="glass rounded-3xl p-5 sm:p-7">
        <div className="mb-5 flex items-center justify-between gap-3"><div><h2 className="text-sm font-bold text-ink">Conditions particulières</h2><p className="mt-1 text-xs text-muted">PDF uniquement · 25 Mo maximum</p></div><span className="grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-brand"><FileText size={18}/></span></div>
        <input ref={inputRef} type="file" accept="application/pdf,.pdf" className="sr-only" onChange={event => { selectFile(event.target.files?.[0]); event.target.value = ''; }}/>
        <button type="button" onClick={() => inputRef.current?.click()} onDragOver={event => { event.preventDefault(); setDragging(true); }} onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false); }} onDrop={event => { event.preventDefault(); setDragging(false); selectFile(event.dataTransfer.files?.[0]); }} className={`grid-bg flex min-h-[250px] w-full flex-col items-center justify-center rounded-2xl border border-dashed px-5 text-center transition ${dragging ? 'drop-active border-primary' : 'border-line hover:border-primary/50 hover:bg-primary-soft/30'}`} aria-label="Déposer ou sélectionner un fichier PDF">
          <span className={`mb-4 grid h-14 w-14 place-items-center rounded-2xl ${dragging ? 'bg-primary text-white' : 'bg-white text-brand shadow-soft'}`}><CloudUpload size={24}/></span><span className="text-sm font-bold text-ink">Glissez et déposez votre PDF ici</span><span className="mt-1 text-xs text-muted">ou <span className="font-semibold text-primary underline underline-offset-2">parcourez votre appareil</span></span><span className="mt-5 inline-flex items-center gap-2 rounded-full border border-line bg-white px-3 py-1.5 text-[10px] font-semibold text-muted"><LockKeyhole size={12} className="text-brand"/>Format et taille vérifiés par l’API</span>
        </button>
        {file && <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-success-line bg-success-soft/60 p-3.5"><div className="flex min-w-0 items-center gap-3"><span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-white text-success"><FileText size={18}/></span><div className="min-w-0"><div className="truncate text-xs font-bold text-ink">{file.name}</div><div className="mt-1 text-[10px] text-muted">{(file.size / 1024 / 1024).toFixed(1)} Mo · PDF prêt à envoyer</div></div></div><span className="inline-flex items-center gap-1.5 text-[10px] font-bold text-success"><CheckCircle2 size={15}/>Sélectionné</span></div>}
        <ErrorBanner message={error} onDismiss={() => setError('')} className="mt-4"/>
        {isLoading && <div className="mt-4 flex items-center gap-3 rounded-xl border border-primary/15 bg-primary-soft/60 p-4" role="status" aria-live="polite"><span className="h-5 w-5 animate-spin rounded-full border-2 border-primary/20 border-t-primary"/><span className="text-xs font-semibold text-brand">Transmission et validation du document…</span></div>}
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5"><p className="max-w-sm text-[10px] leading-5 text-muted">Le backend valide le format et la taille du fichier avant de poursuivre.</p><button type="submit" disabled={!file || isLoading} aria-busy={isLoading} className="btn-primary inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-5 py-3 text-xs font-bold disabled:cursor-not-allowed disabled:opacity-45">{isLoading ? 'Vérification en cours…' : 'Continuer vers les CG'}<Sparkles size={15}/></button></div>
      </section>

      <aside className="space-y-4"><section className="glass rounded-2xl p-5"><div className="mb-4 flex items-start gap-3"><span className="grid h-9 w-9 place-items-center rounded-xl bg-brand-soft text-brand"><ShieldCheck size={17}/></span><div><h2 className="text-xs font-bold text-ink">Un parcours en trois temps</h2><p className="mt-1 text-[10px] leading-4 text-muted">Chaque étape garde le contrat et les résultats au même endroit.</p></div></div><ol className="space-y-4">{[['01','Importer le CP','Vérification du PDF'],['02','Confirmer les CG','Contrôle de la version proposée'],['03','Lire le rapport','Clauses prioritaires et limites']].map(([num,title,caption],index)=><li key={num} className="flex items-center gap-3"><span className={`grid h-7 w-7 shrink-0 place-items-center rounded-full text-[9px] font-bold ${index === 0 ? 'bg-primary text-white' : 'border border-line bg-white text-muted'}`}>{num}</span><div><div className="text-[11px] font-semibold text-ink">{title}</div><div className="mt-0.5 text-[10px] text-muted">{caption}</div></div></li>)}</ol></section>
        <section className="rounded-2xl border border-line bg-surface-warm p-5"><div className="mb-2 flex items-center gap-2 text-xs font-bold text-brand"><ShieldCheck size={15}/>Pipeline ETICS (données protégées)</div><p className="text-[10px] leading-5 text-muted">Le PDF est extrait page par page, anonymisé avant tout appel LLM et comparé aux Conditions Générales enregistrées dans Oracle 23c pour produire une analyse ciblée T01–T06.</p></section></aside>
    </form>
  </div>;
}
