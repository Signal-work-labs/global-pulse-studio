import React, { useEffect, useState } from 'react';
import { Project } from '../../types';
import { AI_DISABLED_HINT, useFeatures } from '../../features';
import { ProjectContext, ProjectHeader } from '../ProjectHeader';
import { useUrlState } from '../../useUrlState';
import { useReadiness } from '../ProjectSteps';
import { Alert, Empty, Skeleton, Tabs, useConfirm, Working } from '../ui';
import { ExportDialog } from './ExportDialog';
import { PublishPanel } from './PublishPanel';
import { VoiceoverTimeline } from './VoiceoverTimeline';
import { Plan } from './Plan';
import { Reports } from './Reports';
import { LANGUAGES } from '../../languages';
import { ScriptView } from './ScriptView';
import { useScript } from './useScript';

interface Props extends ProjectContext {
  project: Project;
  onRefreshOutline: () => void;
  isGeneratingOutline: boolean;
  onSelectAngle: (title: string) => void;
  onUpdateDuration: (mins: number) => void;
  onUpdateLanguage: (language: string) => void;
  exportAsked: boolean;
  onExportShown: () => void;
}

const TABS = [{ id: 'script', label: 'Script' }, { id: 'plan', label: 'Angle, length and outline' }, { id: 'timeline', label: 'Timeline' }, { id: 'publish', label: 'Prepare post' }];

const SLOW: Record<string, string> = { write: 'Writing the script.', check: 'Checking lines.', extract: 'Finding the facts in your script.', extend: 'Making the script longer.', report: 'Reading the page and citing it.' };

export const ScriptScreen: React.FC<Props> = (p) => {
  const { project } = p;
  const state = useScript(project.id);
  const [tab, setTab] = useUrlState('part', 'script');
  const [focusLine, setFocusLine] = useState('');
  const [reviewing, setReviewing] = useState(false);
  const [reviewJump, setReviewJump] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [handoff, setHandoff] = useState<{ key: string; video: File }>();
  const screenKey = project.id + ':' + (state.script?.id || 'no-script');
  const editingCut = tab === 'timeline' || tab === 'publish';
  const activeStep = tab === 'publish' ? 'export' : tab === 'timeline' ? reviewing ? 'review' : 'edit' : 'script';
  const selectTab = (id: string) => {
    setReviewing(false);
    setTab(id);
  };
  const goToReview = () => {
    setTab('timeline');
    setReviewing(true);
    setReviewJump(n => n + 1);
  };
  // The timeline may still be loading its private draft. Focus the review region
  // once it exists, rather than making keyboard users chase it down the page.
  useEffect(() => {
    if (tab !== 'timeline' || !reviewing || !reviewJump) return;
    let observer: MutationObserver | undefined;
    const focusReview = () => {
      const target = document.getElementById('final-cut-review');
      if (!target) return false;
      target.focus();
      observer?.disconnect();
      return true;
    };
    if (!focusReview()) {
      observer = new MutationObserver(focusReview);
      observer.observe(document.body, { childList: true, subtree: true });
    }
    return () => observer?.disconnect();
  }, [tab, reviewing, reviewJump, screenKey]);
  const readiness = useReadiness(project.id, state.script, state.notice);
  const guide = [
    { id: 'research', title: 'Research', detail: 'Check claims and sources', act: () => p.onStep('facts') },
    { id: 'script', title: 'Script', detail: 'Write the narration', act: () => selectTab('script') },
    { id: 'edit', title: 'Edit', detail: 'Arrange scenes and voice', act: () => selectTab('timeline') },
    { id: 'review', title: 'Review', detail: 'Check the rendered cut', act: goToReview },
    { id: 'export', title: 'Export', detail: 'Prepare the final post', act: () => selectTab('publish') },
  ];
  useEffect(() => {
    if (!p.exportAsked) return;
    setExporting(true);
    p.onExportShown();
  }, [p.exportAsked]);
  const { ask, dialog } = useConfirm();
  const features = useFeatures();
  const working = state.busy !== null;
  const writing = state.busy === 'write';

  const rewrite = (language?: string) => ask({
    title: language ? `Rewrite the script in ${language}?` : 'Rewrite the script?',
    body: 'This replaces the current script and its checks for everyone on the team. Export it first if you want to keep it.',
    action: language ? `Rewrite in ${language}` : 'Rewrite script',
    run: state.write,
  });
  const menu = state.script
    ? [
        { label: 'Check every line again', onSelect: () => state.check(), disabled: working || !features.ai },
        { label: 'Check reports for changes', onSelect: state.watch, disabled: working },
        { label: 'Make it longer', onSelect: state.extend, disabled: working || !features.ai },
        { label: 'Add facts to check list', onSelect: state.extractClaims, disabled: working || !features.ai },
        { label: 'Rewrite script', onSelect: () => rewrite(), disabled: working || !features.ai },
      ]
    : [];

  return (
    <div className="space-y-6">
      {dialog}
      <ProjectHeader {...p} readiness={null} menu={editingCut ? [] : menu}>
        <button className="btn" onClick={() => setExporting(true)}>Rough export</button>
      </ProjectHeader>
      <nav aria-label="Video workflow" className="rounded-lg border border-line bg-surface p-3 sm:p-4 space-y-2">
        <ol className="grid grid-cols-2 sm:grid-cols-5 gap-2">
          {guide.map((step, index) => (
            <li key={step.id} aria-current={activeStep === step.id ? 'step' : undefined}>
              <button type="button" className={`text-left w-full min-h-[44px] rounded border px-3 py-2 ${activeStep === step.id ? 'border-accent text-accent' : 'border-line hover:underline underline-offset-4'}`} onClick={step.act}>
                <span className="block text-sm font-semibold">{index + 1}. {step.title}</span>
                <span className="block text-xs text-muted">{step.detail}</span>
              </button>
            </li>
          ))}
        </ol>
        <p className="meta">Follow these steps for a final cut, or use Rough export for work in progress. The workflow does not certify facts or media rights.</p>
        {readiness && <p className="text-sm"><span className="font-semibold">Research desk:</span> {readiness.unverified_claims + readiness.disputed_claims} unresolved or disputed claims · {readiness.script_lines_open} script lines open for review.</p>}
      </nav>
      {!editingCut && !features.ai && <Alert tone="warn">{AI_DISABLED_HINT}</Alert>}
      {state.error && <Alert>{state.error} {state.retry && <button className="btn-text" disabled={working} onClick={state.retry}>Try again</button>}</Alert>}
      {state.notice && <Alert tone="ok">{state.notice}</Alert>}
      {SLOW[state.busy || ''] ? <Working key={state.busy} label={SLOW[state.busy!]} /> : working && <p role="status" className="meta">Working…</p>}
      <Tabs label="Script" tabs={TABS} value={tab} onChange={selectTab}>
        <VoiceoverTimeline key={'timeline-' + screenKey} open={tab === 'timeline'} project={project} script={state.script} pkg={state.pkg}
          sceneBusy={working} onStageVisual={state.stageCommons} onUploadVisual={state.uploadVisual}
          onScript={shot => { if (shot) setFocusLine((shot.act_index - 1) + '-' + (shot.beat_index - 1)); selectTab('script'); }} onCutChange={() => setHandoff(undefined)} onPublish={video => { setHandoff({ key: screenKey, video }); selectTab('publish'); }} />
        <PublishPanel key={screenKey} open={tab === 'publish'} imported={handoff?.key === screenKey ? handoff.video : undefined}
          project={project} script={state.script} onExport={() => setExporting(true)} />
        {editingCut ? null : tab === 'plan' ? (
          <Plan {...p} />
        ) : state.loading ? (
          <Skeleton label="Loading script" />
        ) : state.script ? (
          <ScriptView script={state.script} project={project} state={state} focusLine={focusLine} onFocusHandled={() => setFocusLine('')} canAct={features.ai && !working} onRewrite={() => rewrite(LANGUAGES.find((l) => l.id === project.language)?.label)} />
        ) : !state.error && (
          <div className="space-y-8">
            <Empty title="No script yet">
              <p>The script is written only from this story’s reports and your list of facts. Every factual line must cite one.</p>
              <button className="btn btn-primary" disabled={working || !features.ai} onClick={state.write}>{writing ? 'Writing…' : 'Write script'}</button>
            </Empty>
            <Reports projectId={project.id} topic={project.title} />
          </div>
        )}
      </Tabs>
      {exporting && <ExportDialog project={project} script={state.script} pkg={state.pkg} onClose={() => setExporting(false)} />}
    </div>
  );
};
