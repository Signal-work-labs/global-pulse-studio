import React, { useState } from 'react';
import { investigationGuides, InvestigationMode, investigationModes, investigationNotes, investigationProjectTitle } from '../investigations';
import { saveBlob, Tabs } from './ui';

const tabs = [...investigationModes];

export function Investigations({ onNewProject }: { onNewProject: (title: string) => void }) {
  const [mode, setMode] = useState<InvestigationMode>('history');
  const [topics, setTopics] = useState({ history: '', theories: '' });
  const [notesByMode, setNotesByMode] = useState<Record<InvestigationMode, string[]>>({ history: [], theories: [] });
  const guide = investigationGuides[mode];
  const topic = topics[mode];
  const notes = notesByMode[mode];
  const title = investigationProjectTitle(mode, topic);
  const hasNotes = !!topic.trim() || notes.some(note => !!note?.trim());
  return (
    <div className="space-y-5">
      <header className="space-y-1">
        <h1>Investigations</h1>
        <p className="text-muted max-w-prose">Research a past event or test a claim without starting from the news feed.</p>
      </header>
      <Tabs label="Investigation type" tabs={tabs} value={mode} onChange={id => {
        if (id === 'history' || id === 'theories') setMode(id);
      }}>
        <div className="max-w-3xl space-y-5">
          <div className="space-y-1">
            <h2>{guide.title}</h2>
            <p className="text-sm text-muted max-w-prose">{guide.intro}</p>
          </div>
          <label className="block">
            <span className="label">{guide.subject}</span>
            <input className="field" value={topic} maxLength={200} placeholder={guide.placeholder}
              onChange={event => setTopics({ ...topics, [mode]: event.target.value })} />
          </label>
          <div className="space-y-3 border-t border-line pt-4">
            {guide.fields.map(([label, placeholder], i) => (
              <label className="block" key={label}>
                <span className="label">{label}</span>
                <textarea className="field" rows={2} maxLength={4000} value={notes[i] || ''} placeholder={placeholder}
                  onChange={event => {
                    const value = event.target.value;
                    setNotesByMode(previous => {
                      const next = [...previous[mode]];
                      next[i] = value;
                      return { ...previous, [mode]: next };
                    });
                  }} />
              </label>
            ))}
          </div>
          <div className="space-y-2 border-t border-line pt-4">
            <div className="flex flex-wrap gap-2">
              <button className="btn btn-primary" type="button" disabled={!hasNotes} onClick={() => saveBlob(
                new Blob([investigationNotes(mode, topic, notes)], { type: 'text/markdown;charset=utf-8' }),
                mode === 'history' ? 'historical-investigation.md' : 'theory-check.md',
              )}>Download notes</button>
              <button className="btn" type="button" disabled={!title} onClick={() => onNewProject(title)}>Start a video project</button>
            </div>
            <p className="meta">Notes stay in this page until you reload. Download them to keep a copy. Starting a project copies the title only; add sources in the project before writing a script.</p>
          </div>
        </div>
      </Tabs>
    </div>
  );
}
