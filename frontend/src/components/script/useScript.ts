import { useEffect, useRef, useState } from 'react';
import { NarrationScript, ScriptBeat, ScriptLine, ProjectProductionPackage, ScriptBriefContext } from '../../types';
import { NEEDS_SOURCE } from '../../trust';
import { api } from '../../api/client';

/** Script, its production package, and every action on them, for one project (mount with key={projectId}). */
export const useScript = (projectId: string) => {
  const [script, setScript] = useState<NarrationScript | null>(null);
  const [loading, setLoading] = useState(true);
  const [pkg, setPkg] = useState<ProjectProductionPackage | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [retry, setRetry] = useState<(() => void) | null>(null);
  const live = useRef(true);

  useEffect(() => {
    live.current = true;
    api.getScript(projectId)
      .then((s) => live.current && setScript(s))
      .catch((err) => live.current && err.status !== 404 && setError(err.message))
      .finally(() => live.current && setLoading(false));
    return () => { live.current = false; };
  }, [projectId]);

  useEffect(() => {
    if (!script) return;
    let current = true;
    setPkg(null);
    // The package is a convenience; a failure must not hide the script.
    api.getProductionPackage(projectId).then((p) => current && setPkg(p)).catch(() => undefined);
    return () => { current = false; };
  }, [projectId, script]);

  const run = async (name: string, action: () => Promise<void>) => {
    setBusy(name);
    setError(null);
    setRetry(null);
    setNotice(null);
    try {
      await action();
    } catch (err: any) {
      if (!live.current) return;
      setError(err.message || 'Something went wrong.');
      setRetry(() => () => { run(name, action); });
    } finally {
      if (live.current) setBusy(null);
    }
  };
  const refreshPkg = async () => {
    const p = await api.getProductionPackage(projectId);
    if (live.current) setPkg(p);
  };

  return {
    projectId, script, loading, pkg, busy, error, retry, notice,
    // Rejects on failure, so the editor can keep the text.
    editLine: async (act: number, line: number, next: ScriptLine, expected: ScriptLine) => {
      setBusy('edit');
      try {
        const s = await api.editScriptLine(projectId, act, line, next, expected);
        if (live.current) setScript(s);
      } finally {
        if (live.current) setBusy(null);
      }
    },
    reload: async () => {
      const s = await api.getScript(projectId);
      if (live.current) setScript(s);
    },
    archive: (url: string) => run(`archive-${url}`, async () => {
      const r = await api.archiveSource(projectId, url);
      const s = await api.getScript(projectId);
      if (live.current) { setScript(s); setNotice(r.saved ? 'Saved a new copy to the Wayback Machine.' : 'Linked the newest copy the Wayback Machine already had.'); }
    }),
    watch: () => run('watch', async () => {
      const s = await api.watchScript(projectId);
      if (!live.current) return;
      setScript(s);
      const changed = s.sources.filter((x) => x.watch?.status === 'changed' || x.watch?.status === 'gone').length;
      const unread = s.sources.filter((x) => x.watch?.status === 'unreachable').length;
      setNotice(`${changed ? `${changed} cited report${changed === 1 ? '' : 's'} changed or disappeared. Lines citing them are marked.` : 'No cited report changed.'}${unread ? ` ${unread} could not be read.` : ''}`);
    }),
    write: (brief?: ScriptBriefContext) => run('write', async () => { const s = await api.generateScript(projectId, brief); if (live.current) setScript(s); }),
    // onlyUnchecked: judge new and edited lines only, keeping earlier verdicts.
    check: (onlyUnchecked = false) => run('check', async () => { const s = await api.checkScript(projectId, onlyUnchecked); if (live.current) setScript(s); }),
    extend: () => run('extend', async () => { const s = await api.extendScript(projectId); if (live.current) setScript(s); }),
    // Add a web page as a report and cite it on the line, dropping the missing-source marker.
    addAndCite: (act: number, line: number, beat: ScriptBeat, url: string) => run('report', async () => {
      const report = await api.addReport(projectId, url);
      const seen: ScriptLine = { kind: beat.kind, narration: beat.narration, citations: beat.citations || [], claim_stage: beat.claim_stage || null };
      const narration = beat.narration.replace(NEEDS_SOURCE, '').trim();
      const s = await api.editScriptLine(projectId, act, line, { kind: 'fact', narration, citations: [...seen.citations, report.id] }, seen);
      if (live.current) setScript(s);
    }),
    extractClaims: () => run('extract', async () => {
      const added = await api.extractClaims(projectId);
      if (live.current) setNotice(added.length
        ? `${added.length} fact${added.length === 1 ? '' : 's'} added to Research, not yet checked, with their cited reports attached.`
        : 'Nothing to add: every checkable fact is already in your list.');
    }),
    uploadVisual: (shot: number, file: File, credit?: string) => run(`shot-${shot}`, async () => { await api.uploadAsset(projectId, shot, file, undefined, credit); await refreshPkg(); }),
    stageCommons: (shot: number, title: string) => run('shot-' + shot, async () => { await api.stageCommons(projectId, shot, title); await refreshPkg(); }),
    makeMap: (shot: number) => run(`shot-${shot}`, async () => { await api.generateMap(projectId, shot); await refreshPkg(); }),
    makeImage: (shot: number) => run(`shot-${shot}`, async () => { await api.generateSceneImage(projectId, shot); await refreshPkg(); }),
    removeVisual: (shot: number, assetId: string) => run(`shot-${shot}`, async () => { await api.deleteAsset(projectId, assetId); await refreshPkg(); }),
  };
};

export type ScriptState = ReturnType<typeof useScript>;
