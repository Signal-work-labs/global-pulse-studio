import React from 'react';
import { Project } from '../types';

interface Props { projects: Project[]; value: string | null; onSelect: (id: string) => void; dark?: boolean; }

export const ProjectPicker: React.FC<Props> = ({ projects, value, onSelect, dark }) => (
  <select
    aria-label="Switch project"
    className={`field ${dark ? 'border-nav-ink bg-nav text-white' : ''}`}
    value={value ?? ''}
    onChange={(e) => onSelect(e.target.value)}
  >
    {!projects.some((p) => p.id === value) && <option value={value ?? ''} disabled>{value ? 'Current project' : 'Choose a project'}</option>}
    {projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
  </select>
);
