import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, CalendarDays, Check, CloudUpload, FileCheck2, FileText, Search, Sparkles } from 'lucide-react';
import { Badge } from './Badge.jsx';
import { ErrorBanner } from './ErrorBanner.jsx';
import { PageHeader } from './PageHeader.jsx';

const MAX_FILE_SIZE = 25 * 1024 * 1024;

const MOTIF_LABELS = {
  cg_introuvable: 'Aucune Condition Générale correspondante n’a encore été enregistrée en base pour ce produit. Déposez le PDF de vos Conditions Générales ci-dessous.',
  plusieurs_candidates: 'Plusieurs versions de Conditions Générales correspondent à votre contrat. Choisissez celle qui convient ou déposez un nouveau PDF.',
  aucune_correspondance_fiable: 'Des Conditions Générales existent pour ce produit, mais aucune ne correspond avec certitude à la référence citée. Sélectionnez une candidate ou déposez le PDF exact.',
  cg_non_structuree: 'La Condition Générale trouvée en base ne contient pas encore de clauses structurées. Veuillez déposer son PDF à nouveau.',
};

export function Step2SelectionCG({ cp, isLoading, onBack, onConfirm, onUploadCg }) {
  const recommendations = useMemo(
    () => (Array.isArray(cp?.candidates) ? cp.candidates : (Array.isArray(cp?.cg_recommandees) ? cp.cg_recommandees : [])),
    [cp],
  );
  const [selectedCgId, setSelectedCgId] = useState(recommendations[0]?.cg_id ?? '');
  const [query, setQuery] = useState('');
  const [cgFile, setCgFile] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [showUpload, setShowUpload] = useState(recommendations.length === 0 || cp?.motif === 'cg_introuvable');
  const [error, setError] = useState('');
  const fileInputRef = useRef(null);

  const insurer = cp?.assureur ?? cp?.metadonnees?.assureur ?? 'Non renseigné';
  const product = cp?.produit ?? cp?.metadonnees?.type_assurance ?? 'Produit non renseigné';

  useEffect(() => {
    setSelectedCgId(recommendations[0]?.cg_id ?? '');
    setShowUpload(recommendations.length === 0 || cp?.motif === 'cg_introuvable');
  }, [recommendations, cp?.motif]);

  const filtered = useMemo(
    () => recommendations.filter(item => `${item.titre ?? ''} ${item.cg_id ?? ''} ${item.reference ?? ''}`.toLowerCase().includes(query.trim().toLowerCase())),
    [recommendations, query],
  );

  function pickCgFile(candidate) {
    if (!candidate) return;
    const hasPdfExt = candidate.name.toLowerCase().endsWith('.pdf');
    const isPdf = candidate.type === 'application/pdf' || (!candidate.type && hasPdfExt);
    if (!isPdf) { setCgFile(null); setError('Seuls les fichiers PDF sont acceptés pour les Conditions Générales.'); return; }
    if (candidate.size > MAX_FILE_SIZE) { setCgFile(null); setError('Le fichier dépasse la limite de 25 Mo.'); return; }
    setError('');
    setCgFile(candidate);
  }

  function submit(event) {
    event.preventDefault();
    if (isLoading) return;
    if (showUpload && cgFile) {
      setError('');
      onUploadCg?.(cgFile);
      return;
    }
    if (selectedCgId) {
      setError('');
      onConfirm(selectedCgId);
      return;
    }
    setError('Sélectionnez une CG candidate ou déposez le PDF des Conditions Générales.');
  }

  return <div className="fade mx-auto max-w-5xl">
    <div className="mb-6 flex items-center gap-2 text-[10px] font-semibold text-muted"><span className="rounded-full bg-brand-soft px-3 py-1 text-brand">02 / 03</span><span>Association des documents</span><div className="ml-auto flex gap-1.5" aria-label="Étape 2 sur 3"><i className="h-1.5 w-8 rounded-full bg-success"/><i className="h-1.5 w-8 rounded-full bg-primary"/><i className="h-1.5 w-8 rounded-full bg-line"/></div></div>
    <PageHeader eyebrow="Appariement · Conditions générales" title="Associez les Conditions Générales." description={MOTIF_LABELS[cp?.motif] || 'Sélectionnez une version existante en base ou déposez le PDF des Conditions Générales.'}>
      <Badge tone={cp?.mode === 'demo' ? 'warning' : 'primary'}><Sparkles size={12}/>{cp?.mode === 'demo' ? 'Mode démo' : 'Base Oracle'}</Badge>
    </PageHeader>

    <section className="glass mb-5 flex flex-wrap items-center justify-between gap-4 rounded-2xl p-4">
      <div className="flex min-w-0 items-center gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand"><FileText size={19}/></span>
        <div className="min-w-0">
          <div className="truncate text-xs font-bold text-ink">{cp?.filename ?? 'Conditions particulières'}</div>
          <div className="mt-1 text-[10px] text-muted">{product} · CP #{cp?.cp_id ?? '—'}{cp?.reference_cg ? ` · Réf. CG attendue : ${cp.reference_cg}` : ''}</div>
        </div>
      </div>
      <div className="rounded-xl border border-line bg-surface-warm px-3.5 py-2 text-[10px] text-muted">
        <span className="block uppercase tracking-wide">Assureur détecté</span>
        <strong className="mt-0.5 block text-xs text-ink">{insurer}</strong>
      </div>
    </section>

    <form onSubmit={submit} className="glass rounded-3xl p-5 sm:p-7">
      {recommendations.length > 0 && (
        <div className="mb-6">
          <div className="mb-4 flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="mb-1 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[.14em] text-primary"><Sparkles size={13}/>Versions disponibles en base</div>
              <h2 className="font-display text-lg font-bold text-brand">Conditions générales candidates</h2>
            </div>
            {recommendations.length > 1 && (
              <label className="relative block w-full sm:w-64">
                <span className="sr-only">Rechercher une condition générale</span>
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted"/>
                <input value={query} onChange={event => setQuery(event.target.value)} placeholder="Rechercher une version" className="h-10 w-full rounded-xl border border-line bg-white pl-9 pr-3 text-xs text-ink outline-none placeholder:text-muted focus:border-primary"/>
              </label>
            )}
          </div>
          <fieldset className="space-y-3">
            <legend className="sr-only">Choisir une version des Conditions Générales</legend>
            {filtered.map(item => {
              const selected = !cgFile && String(selectedCgId) === String(item.cg_id);
              return <label key={item.cg_id} className={`flex cursor-pointer items-start gap-3 rounded-2xl border p-4 transition sm:items-center ${selected ? 'border-primary/40 bg-primary-soft/55 ring-2 ring-primary/10' : 'border-line bg-white hover:border-primary/25'}`}>
                <input type="radio" name="selectedCgId" value={item.cg_id} checked={selected} onChange={() => { setCgFile(null); setSelectedCgId(item.cg_id); setError(''); }} className="mt-1 h-4 w-4 accent-primary sm:mt-0"/>
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface-warm text-brand"><FileCheck2 size={18}/></span>
                <span className="min-w-0 flex-1">
                  <span className="block text-xs font-bold text-ink sm:text-sm">{item.titre ?? item.cg_id}</span>
                  <span className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-muted">
                    {item.nb_pages != null && <span className="inline-flex items-center gap-1"><FileText size={12}/>{item.nb_pages} pages</span>}
                    <span className="inline-flex items-center gap-1"><CalendarDays size={12}/>{item.date_revision ? `Effet ${item.date_revision}` : 'Date non indiquée'}</span>
                    <span>Version #{item.cg_id}</span>
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-2">
                  {item.score_match != null && <Badge tone="primary">{Math.round(item.score_match * 100)} %</Badge>}
                  {selected && <span className="inline-flex items-center gap-1 text-[10px] font-bold text-primary"><Check size={13}/>Sélectionnée</span>}
                </span>
              </label>;
            })}
          </fieldset>
        </div>
      )}

      <div className="mb-4 flex items-center justify-between gap-2">
        <div>
          <div className="mb-1 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[.14em] text-primary"><CloudUpload size={13}/>Dépôt PDF</div>
          <h2 className="font-display text-base font-bold text-brand">Déposer une nouvelle CG (PDF)</h2>
        </div>
        {recommendations.length > 0 && (
          <button type="button" onClick={() => setShowUpload(v => !v)} className="rounded-xl border border-line bg-white px-3 py-2 text-[11px] font-semibold text-brand hover:bg-surface-warm">
            {showUpload ? 'Masquer le dépôt PDF' : 'Déposer une nouvelle CG (PDF)'}
          </button>
        )}
      </div>

      {showUpload && (
        <div className="mb-4">
          <input ref={fileInputRef} type="file" accept="application/pdf,.pdf" className="sr-only" onChange={event => { pickCgFile(event.target.files?.[0]); event.target.value = ''; }}/>
          <button type="button" onClick={() => fileInputRef.current?.click()} onDragOver={event => { event.preventDefault(); setDragging(true); }} onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false); }} onDrop={event => { event.preventDefault(); setDragging(false); pickCgFile(event.dataTransfer.files?.[0]); }} className={`grid-bg flex min-h-[180px] w-full flex-col items-center justify-center rounded-2xl border border-dashed px-5 text-center transition ${dragging ? 'drop-active border-primary' : 'border-line hover:border-primary/50 hover:bg-primary-soft/30'}`}>
            <span className={`mb-3 grid h-12 w-12 place-items-center rounded-2xl ${dragging ? 'bg-primary text-white' : 'bg-white text-brand shadow-soft'}`}><CloudUpload size={22}/></span>
            <span className="text-xs font-bold text-ink">Glissez et déposez le PDF des Conditions Générales ici</span>
            <span className="mt-1 text-[11px] text-muted">ou <span className="font-semibold text-primary underline underline-offset-2">parcourez votre appareil</span> · PDF 25 Mo max</span>
          </button>
          {cgFile && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-success-line bg-success-soft/60 p-3">
              <div className="flex min-w-0 items-center gap-3">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-white text-success"><FileText size={16}/></span>
                <div className="min-w-0">
                  <div className="truncate text-xs font-bold text-ink">{cgFile.name}</div>
                  <div className="text-[10px] text-muted">{(cgFile.size / 1024 / 1024).toFixed(1)} Mo · Prêt pour extraction & analyse T01–T06</div>
                </div>
              </div>
              <button type="button" onClick={() => setCgFile(null)} className="text-[10px] font-semibold text-muted hover:text-ink">Retirer</button>
            </div>
          )}
        </div>
      )}

      <ErrorBanner message={error} onDismiss={() => setError('')} className="mt-4"/>
      {isLoading && <div className="mt-4 flex items-center gap-3 rounded-xl border border-primary/15 bg-primary-soft/50 p-4" role="status" aria-live="polite"><span className="h-5 w-5 animate-spin rounded-full border-2 border-primary/20 border-t-primary"/><span className="text-xs font-medium text-brand">Structuration de la CG et évaluation T01–T06 en cours… (cela peut prendre 30 à 90 secondes)</span></div>}
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5">
        <button type="button" onClick={onBack} disabled={isLoading} className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-line bg-white px-4 py-3 text-xs font-semibold text-muted transition hover:bg-surface-warm disabled:opacity-50"><ArrowLeft size={15}/>Retour</button>
        <button type="submit" disabled={isLoading || (!cgFile && !selectedCgId)} aria-busy={isLoading} className="btn-primary inline-flex min-h-11 items-center gap-2 rounded-xl px-5 py-3 text-xs font-bold disabled:cursor-not-allowed disabled:opacity-45">
          {isLoading ? 'Analyse en cours…' : (cgFile ? 'Importer la CG et analyser' : 'Lancer l’analyse')}
          {isLoading ? <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"/> : <FileCheck2 size={16}/>}
        </button>
      </div>
    </form>
  </div>;
}
