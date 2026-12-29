import React from 'react';
import { Compass, FolderOpen, FileText, FlaskConical, Landmark, Rss, CalendarDays } from 'lucide-react';
import { Project } from '../types';
import { ProjectPicker } from './ProjectPicker';

// Internal ids are kept stable so existing #/warroom/... links keep working.
export type ActiveTab = 'radar' | 'projects' | 'warroom' | 'studio' | 'sources' | 'investigations' | 'content';

const TABS = {
  radar: { label: 'News', Icon: Compass },
  investigations: { label: 'Investigations', Icon: Landmark },
  projects: { label: 'Projects', Icon: FolderOpen },
  content: { label: 'Content Desk', Icon: CalendarDays },
  sources: { label: 'Feeds', Icon: Rss },
  warroom: { label: 'Research', Icon: FlaskConical },
  studio: { label: 'Script', Icon: FileText },
};
export const TAB_NAMES = Object.fromEntries(Object.entries(TABS).map(([id, t]) => [id, t.label])) as Record<ActiveTab, string>;
const MOBILE: ActiveTab[] = ['radar', 'investigations', 'projects', 'content', 'warroom', 'studio', 'sources'];

interface Props {
  activeTab: ActiveTab;
  onTabChange: (tab: ActiveTab) => void;
  email: string | null;
  projects: Project[];
  projectId: string | null;
  onSelectProject: (id: string) => void;
}

const SignOut: React.FC<{ email: string }> = ({ email }) => (
  <a href="/api/auth/logout" aria-label={`Sign out ${email}`} className="inline-flex items-center min-h-[44px] text-sm text-nav-ink hover:text-white hover:underline">Sign out</a>
);

/** Sidebar on wide screens; a top bar with the same destinations below that. */
export const Navbar: React.FC<Props> = ({ activeTab, onTabChange, email, projects, projectId, onSelectProject }) => {
  const item = (tab: ActiveTab) => {
    const { label, Icon } = TABS[tab];
    const on = activeTab === tab;
    return (
      <button
        key={tab}
        onClick={() => onTabChange(tab)}
        aria-current={on ? 'page' : undefined}
        className={`flex w-full items-center gap-3 min-h-[40px] px-3 rounded-md text-sm font-medium ${on ? 'bg-nav-raised text-white' : 'text-nav-ink hover:bg-nav-raised hover:text-white'}`}
      >
        <Icon className="w-4 h-4 shrink-0" aria-hidden />
        {label}
      </button>
    );
  };
  return (
    <header className="on-nav bg-nav text-white sticky top-0 z-40 lg:h-screen lg:w-60 lg:shrink-0">
      <div className="hidden lg:flex flex-col h-full p-3 overflow-y-auto">
        <p className="px-3 py-3 font-semibold">Global Pulse Studio</p>
        <nav aria-label="Main" className="mt-2 space-y-6">
          <div className="space-y-1">{item('radar')}{item('investigations')}{item('projects')}{item('content')}{item('sources')}</div>
          <div className="space-y-1">
            <p className="px-3 pb-1 text-sm text-nav-ink">Current project</p>
            {projects.length > 0 && (
              <div className="px-1 pb-2"><ProjectPicker projects={projects} value={projectId} onSelect={onSelectProject} dark /></div>
            )}
            {item('warroom')}{item('studio')}
          </div>
        </nav>
        {email && (
          <div className="mt-auto px-3 pt-4 border-t border-nav-raised">
            <p className="text-sm break-words">{email}</p>
            <SignOut email={email} />
          </div>
        )}
      </div>
      <div className="lg:hidden px-4 sm:px-6">
        <div className="flex items-center justify-between">
          <p className="py-2 font-semibold">Global Pulse Studio</p>
          {email && <SignOut email={email} />}
        </div>
        <nav aria-label="Main" className="flex gap-4 overflow-x-auto sm:gap-8">
          {MOBILE.map((tab) => (
            <button
              key={tab}
              onClick={() => onTabChange(tab)}
              aria-current={activeTab === tab ? 'page' : undefined}
              className={`min-h-[44px] shrink-0 border-b-2 text-sm font-medium ${activeTab === tab ? 'border-white text-white' : 'border-transparent text-nav-ink'}`}
            >
              {TABS[tab].label}
            </button>
          ))}
        </nav>
      </div>
    </header>
  );
};
