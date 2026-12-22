import React, { useState } from 'react';
import { Project } from '../../types';
import { ProjectContext, ProjectHeader } from '../ProjectHeader';
import { useUrlState } from '../../useUrlState';
import { useReadiness } from '../ProjectSteps';
import { day, Empty, Ext, Tabs } from '../ui';
import { ClaimList } from './ClaimList';
import { Disagreements } from './Disagreements';
import { Readiness } from './Readiness';

interface Props extends ProjectContext {
  project: Project;
  onRefresh: () => void;
  isRefreshing: boolean;
  onWriteScript: () => void;
  onFindDisagreements: () => void;
  isFinding: boolean;
}

export const Research: React.FC<Props> = (p) => {
  const { project } = p;
  const [tab, setTab] = useUrlState('research', 'claims');
  const [version, setVersion] = useState(0);
  const readiness = useReadiness(project.id, version, p.isRefreshing);

  const d = project.dossier;
  const tabs = [
    { id: 'claims', label: readiness ? `Facts to check (${readiness.total_claims})` : 'Facts to check' },
    { id: 'disagree', label: `Outlets compared (${d?.contradictions.length || 0})` },
    { id: 'timeline', label: `Timeline (${d?.timeline_events.length || 0})` },
    { id: 'people', label: 'People and places' },
    { id: 'sources', label: `Sources (${d?.citations.length || 0})` },
  ];

  return (
    <div className="space-y-6">
      <ProjectHeader {...p} readiness={readiness} menu={[{ label: p.isRefreshing ? 'Refreshing…' : 'Refresh research', onSelect: p.onRefresh, disabled: p.isRefreshing }]}>
        <button className="btn btn-primary" onClick={p.onWriteScript}>Write the script</button>
      </ProjectHeader>

      {project.lead_provenance && <section className="panel space-y-2" aria-label="Original publisher lead">
        <h2>Original publisher lead</h2>
        <p className="meta">Private draft · Not an independently verified claim</p>
        <Ext href={project.lead_provenance.url}>{project.lead_provenance.title}</Ext>
        <p className="meta">{project.lead_provenance.publisher_date || project.lead_provenance.published_at || 'Publisher date unavailable'}</p>
        <p className="meta">Read the original before adding facts to check. The inbox review status is unchanged.</p>
      </section>}

      {readiness && <Readiness readiness={readiness} />}

      <Tabs label="Research" tabs={tabs} value={tab} onChange={setTab}>
        {tab === 'claims' ? (
          <ClaimList key={project.id} projectId={project.id} onChanged={() => setVersion((v) => v + 1)} />
        ) : !d ? (
          <Empty title="No research yet">
            <p>Build a timeline, list of people and sources from this story’s coverage.</p>
            <button className="btn btn-primary" onClick={p.onRefresh} disabled={p.isRefreshing}>{p.isRefreshing ? 'Building…' : 'Build research'}</button>
          </Empty>
        ) : tab === 'disagree' ? (
          <Disagreements items={d.contradictions} onFind={p.onFindDisagreements} isFinding={p.isFinding} />
        ) : tab === 'timeline' ? (
          <ol className="divide-y divide-line max-w-3xl">
            {d.timeline_events.length === 0 && <li className="text-muted">No dated events found in the coverage.</li>}
            {d.timeline_events.map((e, i) => (
              <li key={i} className="py-3 sm:grid sm:grid-cols-[8rem_1fr] gap-4">
                <span className="meta tabular-nums">{e.date}</span>
                <div className="min-w-0"><p><Ext href={e.url}>{e.event}</Ext></p><p className="meta">{e.source}</p></div>
              </li>
            ))}
          </ol>
        ) : tab === 'people' ? (
          <div className="grid lg:grid-cols-2 gap-8">
            <section>
              <h2>Who is involved</h2>
              <ul className="mt-2 divide-y divide-line">
                {d.stakeholders.length === 0 && <li className="text-muted">Nobody detected.</li>}
                {d.stakeholders.map((s, i) => (
                  <li key={i} className="py-3">
                    <h3>{s.actor}</h3>
                    <p className="text-sm">{s.role}</p>
                    {s.example_headline && <p className="meta mt-1">For example: {s.example_headline}</p>}
                  </li>
                ))}
              </ul>
            </section>
            <section>
              <h2>Places</h2>
              <h3 className="mt-3">Strategic narrow passages</h3>
              <p className="text-muted">{d.geography.chokepoints.join(', ') || 'None detected'}</p>
              <h3 className="mt-3">Corridors</h3>
              <p className="text-muted">{d.geography.key_corridors.join(', ') || 'None detected'}</p>
            </section>
          </div>
        ) : (
          <ul className="divide-y divide-line max-w-3xl">
            {d.citations.length === 0 && <li className="text-muted">No sources yet.</li>}
            {d.citations.map((c, i) => (
              <li key={i} className="py-3"><Ext href={c.url}>{c.title}</Ext><p className="meta mt-1">{p.outletName(c.source_id)}, {day(c.published_at)}</p></li>
            ))}
          </ul>
        )}
      </Tabs>
    </div>
  );
};
