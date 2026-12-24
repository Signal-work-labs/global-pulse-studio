import React, { useEffect, useState } from 'react';
import { CheckCircle2 } from 'lucide-react';
import { ProjectReadiness } from '../types';
import { api } from '../api/client';
import { progress, StepId } from '../steps';

/** Reloads whenever any of `deps` changes; the last answer stays up meanwhile. */
export const useReadiness = (projectId: string, ...deps: unknown[]) => {
  const [readiness, setReadiness] = useState<ProjectReadiness | null>(null);
  useEffect(() => {
    let live = true;
    api.getProjectReadiness(projectId).then((r) => live && setReadiness(r)).catch(() => live && setReadiness(null));
    return () => { live = false; };
  }, [projectId, ...deps]);
  return readiness?.project_id === projectId ? readiness : null;
};

export const STEPS: [StepId, string][] = [['story', 'Choose story'], ['facts', 'Check facts'], ['script', 'Write script'], ['export', 'Export']];

export const ProjectSteps: React.FC<{ readiness: ProjectReadiness; onStep: (step: StepId) => void }> = ({ readiness, onStep }) => {
  const { current, done, next } = progress(readiness);
  return (
    <nav aria-label="Project steps" className="rounded-lg border border-line bg-surface px-4 sm:px-6 py-3">
      <ol className="grid grid-cols-2 sm:flex sm:flex-wrap gap-x-6">
        {STEPS.map(([id, label], i) => {
          const on = id === current;
          const ok = !on && done.includes(id);
          return (
            <li key={id} aria-current={on ? 'step' : undefined}>
              <button className={`inline-flex items-center gap-2 min-h-[44px] sm:min-h-[36px] text-sm hover:underline underline-offset-4 ${on ? 'font-semibold text-accent' : 'text-muted'}`} onClick={() => onStep(id)}>
                {ok ? <CheckCircle2 className="w-5 h-5 text-ok" aria-hidden /> : (
                  <span aria-hidden className={`inline-flex items-center justify-center w-5 h-5 rounded-full text-sm ${on ? 'bg-accent text-on-accent' : 'bg-idle'}`}>{i + 1}</span>
                )}
                {label}{ok && <span className="sr-only"> (done)</span>}
              </button>
            </li>
          );
        })}
      </ol>
      <p className="mt-1 text-sm"><span className="font-semibold">Next:</span> {next}</p>
    </nav>
  );
};
