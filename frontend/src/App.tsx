import React, { useState, useEffect } from 'react';
import { Navbar, ActiveTab, TAB_NAMES } from './components/Navbar';
import { NewProjectDialog } from './components/NewProjectDialog';
import { Investigations } from './components/Investigations';
import { Discover } from './components/discover/Discover';
import { Research } from './components/research/Research';
import { ScriptScreen } from './components/script/ScriptScreen';
import { ContentDesk } from './components/ContentDesk';
import { Projects } from './components/Projects';
import { Feeds } from './components/feeds/Feeds';
import { Toast, ToastMessage } from './components/Toast';
import { Alert, Empty, Skeleton, useConfirm } from './components/ui';
import { EventCluster, Project, Source, SourceCreate } from './types';
import { StepId } from './steps';
import { api } from './api/client';
import { IsAdmin } from './me';

const TABS: ActiveTab[] = ['radar', 'projects', 'warroom', 'studio', 'sources', 'investigations', 'content']; // old #/india links fall back to Discover

// URL hash mirrors the view (#/warroom/proj_123) so refresh, bookmarks and back/forward work.
const parseHash = (): { tab: ActiveTab; projectId: string | null } => {
  const [, tab, projectId] = window.location.hash.split('?')[0].split('/');
  return {
    tab: TABS.includes(tab as ActiveTab) ? (tab as ActiveTab) : 'radar',
    projectId: projectId ? decodeURIComponent(projectId) : null,
  };
};

export const App: React.FC<{ me: { email: string | null; is_admin: boolean } }> = ({ me }) => {
  const [activeTab, setActiveTab] = useState<ActiveTab>(() => parseHash().tab);
  const [storyVersion, setStoryVersion] = useState(0);
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(() => parseHash().projectId);
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [loadingSources, setLoadingSources] = useState(false);
  const [isScanning, setIsScanning] = useState(false);
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const [isRefreshingDossier, setIsRefreshingDossier] = useState(false);
  const [isGeneratingOutline, setIsGeneratingOutline] = useState(false);
  const [isFindingContradictions, setIsFindingContradictions] = useState(false);
  const [isSeeding, setIsSeeding] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [investigationTitle, setInvestigationTitle] = useState('');
  const [seenInvestigations, setSeenInvestigations] = useState(false);
  useEffect(() => { if (activeTab === 'investigations') setSeenInvestigations(true); }, [activeTab]);

  const [projectError, setProjectError] = useState<string | null>(null);
  const [projectsLoaded, setProjectsLoaded] = useState(false);
  const { ask, dialog: confirmDialog } = useConfirm();

  const addToast = (type: 'success' | 'error' | 'info', title: string, description?: string, retry?: () => void) => {
    const id = Math.random().toString(36).substring(2, 9);
    setToasts((prev) => [...prev.filter((t) => t.title !== title), { id, type, title, description, retry }]);
    if (type === 'error') return; // stays until dismissed
    setTimeout(() => removeToast(id), 5000);
  };

  const removeToast = (id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  };

  const fetchProjects = async (selectLatestId?: string) => {
    try {
      const data = await api.getProjects();
      setProjects(data);
      setProjectsLoaded(true);
      if (selectLatestId) {
        setActiveProjectId(selectLatestId);
      } else if (!activeProjectId && data.length > 0) {
        setActiveProjectId(data[0].id);
      }
    } catch (err: any) {
      console.error('Failed to load projects:', err);
      setProjectError(err.message);
    }
  };

  const fetchSources = async () => {
    setLoadingSources(true);
    try {
      const data = await api.getSources();
      setSources(data);
      // Auto-seed only on first visit, so a user who deliberately removed every source doesn't get them back.
      let firstVisit = true;
      try {
        firstVisit = !localStorage.getItem('gps_sources_seeded');
      } catch {
        // storage unavailable: fall back to seeding once per page load
      }
      if (data.length === 0 && firstVisit) {
        handleSeedDefaults();
      }
    } catch (err: any) {
      console.error('Failed to load sources:', err);
      addToast('error', 'Feeds not loaded', err.message, fetchSources);
    } finally {
      setLoadingSources(false);
    }
  };

  useEffect(() => {
    fetchProjects();
    fetchSources();
    const onHashChange = () => {
      const { tab, projectId } = parseHash();
      setActiveTab(tab);
      if (projectId) setActiveProjectId(projectId);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  useEffect(() => {
    const hash = `#/${activeTab}${activeProjectId ? `/${encodeURIComponent(activeProjectId)}` : ''}`;
    const [path, query] = window.location.hash.split('?');
    if (path === hash) return;
    // Filling in the default project, or switching project on a screen that isn't about one, keeps that screen's state.
    const at = parseHash();
    const sameView = at.tab === activeTab && (!at.projectId || activeTab === 'radar');
    if (sameView && path) window.history.replaceState(null, '', query ? `${hash}?${query}` : hash);
    else window.location.hash = hash;
  }, [activeTab, activeProjectId]);

  // Fetch full details of active project whenever activeProjectId changes
  useEffect(() => {
    setProjectError(null);
    setActiveProject((prev) => (prev?.id === activeProjectId ? prev : null)); // never show the previous project as this one
    if (!activeProjectId) {
      return;
    }

    // Ignore responses for a project the user has already switched away from.
    let current = true;
    api
      .getProject(activeProjectId)
      .then((data) => current && setActiveProject(data))
      .catch((err) => {
        if (!current) return;
        console.error('Failed to fetch full project details:', err);
        setProjectError(err.message);
      });
    return () => {
      current = false;
    };
  }, [activeProjectId]);

  // A slow action must not bring back a project the user has left.
  const keepIfActive = (updated: Project) => setActiveProject((prev) => (prev?.id === updated.id ? updated : prev));

  // Actions
  const handleScan = async () => {
    setIsScanning(true);
    try {
      const summary = await api.scanFeeds();
      addToast(
        'success',
        'News fetched',
        `${summary.new_articles_ingested} new articles, ${summary.clusters_created_or_updated} stories updated.`
      );
      setStoryVersion((v) => v + 1);
      await fetchSources();
    } catch (err: any) {
      console.error('Feed scan failed:', err);
      addToast('error', 'News not fetched', err.message, handleScan);
    } finally {
      setIsScanning(false);
    }
  };

  // Create a project with its dossier and outline; roll the project back if synthesis fails.
  const createInitializedProject = async (data: Parameters<typeof api.createProject>[0]) => {
    const newProj = await api.createProject(data);
    try {
      await api.generateDossier(newProj.id);
      await api.generateOutline(newProj.id);
    } catch (err) {
      await api.deleteProject(newProj.id).catch(() => undefined);
      throw err;
    }
    return newProj;
  };

  const handleCreateProjectFromCluster = async (cluster: EventCluster) => {
    const existing = projects.find((p) => p.cluster_id === cluster.id);
    if (existing) {
      setActiveProjectId(existing.id);
      setActiveTab('warroom');
      addToast('info', 'Project reopened', `You already have a project on "${existing.title}".`);
      return;
    }
    setIsCreatingProject(true);
    try {
      const newProj = await createInitializedProject({
        title: cluster.headline,
        cluster_id: cluster.id,
        target_duration_mins: 18,
      });
      await fetchProjects(newProj.id);
      setActiveTab('warroom');
      addToast('success', 'Project created', `Now researching "${newProj.title}".`);
    } catch (err: any) {
      console.error('Failed to create project:', err);
      addToast('error', 'Project not created', err.message, () => handleCreateProjectFromCluster(cluster));
    } finally {
      setIsCreatingProject(false);
    }
  };

  const handleNewProject = async (title: string, language: string) => {
    const data = { title, target_duration_mins: 18, language };
    // Investigations start blank so current reporting is not pulled into a historical project.
    const newProj = await (investigationTitle ? api.createProject(data) : createInitializedProject(data));
    setNewProjectOpen(false);
    setInvestigationTitle('');

    await fetchProjects(newProj.id);
    setActiveTab('warroom');
    addToast('success', 'Project created', title);
  };

  const handleRefreshDossier = async () => {
    if (!activeProject) return;
    setIsRefreshingDossier(true);
    try {
      await api.generateDossier(activeProject.id);
      const updated = await api.getProject(activeProject.id);
      keepIfActive(updated);
      addToast('success', 'Research updated', 'Timeline, stakeholders and sources refreshed.');
    } catch (err: any) {
      console.error('Failed to refresh dossier:', err);
      addToast('error', 'Research not refreshed', err.message, handleRefreshDossier);
    } finally {
      setIsRefreshingDossier(false);
    }
  };

  const handleFindContradictions = async () => {
    if (!activeProject) return;
    setIsFindingContradictions(true);
    try {
      const dossier = await api.findContradictions(activeProject.id);
      keepIfActive(await api.getProject(activeProject.id));
      addToast(
        dossier.contradictions.length ? 'success' : 'info',
        'Reports compared',
        dossier.contradictions.length
          ? `${dossier.contradictions.length} verified disagreement(s) found.`
          : 'No factual disagreements found between the reports.'
      );
    } catch (err: any) {
      addToast('error', 'Reports not compared', err.message, handleFindContradictions);
    } finally {
      setIsFindingContradictions(false);
    }
  };

  const handleRefreshOutline = async () => {
    if (!activeProject) return;
    setIsGeneratingOutline(true);
    try {
      await api.generateOutline(activeProject.id);
      const updated = await api.getProject(activeProject.id);
      keepIfActive(updated);
      addToast('success', 'Outline updated', 'Five-act outline refreshed.');
    } catch (err: any) {
      console.error('Failed to generate outline:', err);
      addToast('error', 'Outline not generated', err.message, handleRefreshOutline);
    } finally {
      setIsGeneratingOutline(false);
    }
  };

  const handleSelectAngle = async (angleTitle: string) => {
    if (!activeProject) return;
    try {
      await api.updateProject(activeProject.id, { selected_angle: angleTitle });
      // Re-generate outline calibrated to this lens
      await api.generateOutline(activeProject.id);
      const updated = await api.getProject(activeProject.id);
      keepIfActive(updated);
      addToast('success', 'Angle selected', angleTitle);
    } catch (err: any) {
      console.error('Failed to set angle:', err);
      addToast('error', 'Angle not changed', err.message);
    }
  };

  const handleUpdateDuration = async (mins: number) => {
    if (!activeProject) return;
    try {
      await api.updateProject(activeProject.id, { target_duration_mins: mins });
      await api.generateOutline(activeProject.id);
      const updated = await api.getProject(activeProject.id);
      keepIfActive(updated);
      addToast('info', 'Length updated', `Target length is now ${mins} minutes.`);
    } catch (err: any) {
      console.error('Failed to update duration:', err);
      addToast('error', 'Length not changed', err.message);
    }
  };

  const handleUpdateLanguage = async (language: string) => {
    if (!activeProject) return;
    try {
      await api.updateProject(activeProject.id, { language });
      keepIfActive(await api.getProject(activeProject.id));
      addToast('info', 'Language updated', 'Write the script again to use it.');
    } catch (err: any) {
      addToast('error', 'Language not changed', err.message);
    }
  };

  const handleSeedDefaults = async () => {
    setIsSeeding(true);
    try {
      const data = await api.seedSources();
      setSources(data);
      try {
        localStorage.setItem('gps_sources_seeded', '1');
      } catch {
        // ignore: only affects first-visit auto-seeding
      }
      addToast('success', 'Default feeds added', `${data.length} news feeds are set up.`);
    } catch (err: any) {
      console.error('Failed to seed feeds:', err);
      addToast('error', 'Feeds not added', err.message, handleSeedDefaults);
    } finally {
      setIsSeeding(false);
    }
  };

  const handleCreateSource = async (sourceData: SourceCreate) => {
    const newSrc = await api.createSource(sourceData);
    setSources((prev) => [...prev, newSrc]);
    addToast('success', 'Feed added', newSrc.name);
  };

  const handleUpdateSource = async (sourceId: string, { id: _id, ...data }: SourceCreate) => {
    const updated = await api.updateSource(sourceId, data);
    setSources((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
    addToast('success', 'Feed updated', updated.name);
  };

  const handleToggleSource = async (source: Source) => {
    try {
      const updated = await api.updateSource(source.id, { is_active: !source.is_active });
      setSources((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      addToast('info', updated.is_active ? 'Feed resumed' : 'Feed paused', updated.name);
    } catch (err: any) {
      addToast('error', 'Feed not updated', err.message);
    }
  };

  const handleDeleteSource = (source: Source) =>
    ask({
      title: `Delete ${source.name}?`,
      body: 'All its articles are deleted too, for everyone on the team. This cannot be undone.',
      action: 'Delete feed',
      run: async () => {
        try {
          await api.deleteSource(source.id);
          setSources((prev) => prev.filter((s) => s.id !== source.id));
          addToast('success', 'Feed deleted', source.name);
          setStoryVersion((v) => v + 1); // its articles (and stories only it covered) are gone
        } catch (err: any) {
          addToast('error', 'Feed not deleted', err.message);
        }
      },
    });

  const handleDeleteProject = () => {
    const doomed = activeProject;
    if (!doomed) return;
    ask({
      title: 'Delete this project?',
      body: `“${doomed.title}”, with its research, facts and script, is deleted for everyone on the team. This cannot be undone.`,
      action: 'Delete project',
      run: async () => {
        try {
          await api.deleteProject(doomed.id);
          const remaining = projects.filter((p) => p.id !== doomed.id);
          setProjects(remaining);
          setActiveProjectId((id) => (id === doomed.id ? remaining[0]?.id ?? null : id));
          addToast('success', 'Project deleted', doomed.title);
        } catch (err: any) {
          addToast('error', 'Project not deleted', err.message);
        }
      },
    });
  };

  const pageName = `${TAB_NAMES[activeTab]}${(activeTab === 'warroom' || activeTab === 'studio') && activeProject ? `: ${activeProject.title}` : ''}`;
  useEffect(() => { document.title = `${pageName} | Global Pulse Studio`; }, [pageName]);
  // If the control that changed the screen went with it, keyboard users would be sent back to the top of the page.
  useEffect(() => {
    if (document.activeElement === document.body) document.getElementById('main')?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [activeTab]);

  const [exportAsked, setExportAsked] = useState(false); // step 4 clicked: open the dialog once the Script screen is up
  const handleStep = (step: StepId) => {
    setExportAsked(step === 'export');
    setActiveTab(step === 'story' ? 'radar' : step === 'facts' ? 'warroom' : 'studio');
  };

  const context = {
    onStep: handleStep,
    projects,
    onSelectProject: setActiveProjectId,
    onNewProject: () => { setInvestigationTitle(''); setNewProjectOpen(true); },
    onDeleteProject: handleDeleteProject,
    canDelete: !!activeProject && me.is_admin,
    outletName: (id: string) => sources.find((s) => s.id === id)?.name || id,
  };

  return (
    <IsAdmin.Provider value={me.is_admin}>
    <div className="min-h-screen lg:flex">
      {/* A button, not #main: the hash holds the current view. */}
      <button className="btn btn-primary sr-only focus:not-sr-only focus:fixed focus:z-50 focus:top-2 focus:left-2" onClick={() => document.getElementById('main')?.focus()}>Skip to content</button>
      <Navbar activeTab={activeTab} onTabChange={setActiveTab} email={me.email} projects={projects} projectId={activeProjectId} onSelectProject={setActiveProjectId} />
      <div className="flex-1 min-w-0">
      <p role="status" className="sr-only">{pageName}</p>

      <main id="main" tabIndex={-1} className="max-w-7xl mx-auto px-4 sm:px-8 py-5 sm:py-8 outline-none">
        {activeTab === 'radar' && (
          <Discover
            version={storyVersion}
            sources={sources}
            onResearch={handleCreateProjectFromCluster}
            onOpenDraft={async id => {
              await fetchProjects(id);
              handleStep("facts");
            }}
            onNewProject={context.onNewProject}
            isCreating={isCreatingProject}
            onScan={handleScan}
            isScanning={isScanning}
          />
        )}
        {(activeTab === 'investigations' || seenInvestigations) && <div hidden={activeTab !== 'investigations'}>
          <Investigations onNewProject={title => { setInvestigationTitle(title); setNewProjectOpen(true); }} />
        </div>}
        {activeTab === 'projects' && <Projects email={me.email} onNewProject={context.onNewProject} onOpen={(id, step) => { setActiveProjectId(id); handleStep(step); }} />}
        {activeTab === 'content' && <ContentDesk onOpenScript={id => { setActiveProjectId(id); setActiveTab('studio'); }} onNewProject={context.onNewProject} />}
        {activeTab === 'sources' && (
          <Feeds
            sources={sources}
            loading={loadingSources}
            onSeedDefaults={handleSeedDefaults}
            isSeeding={isSeeding}
            onCreate={handleCreateSource}
            onUpdate={handleUpdateSource}
            onToggle={handleToggleSource}
            onDelete={me.is_admin ? handleDeleteSource : undefined}
          />
        )}
        {(activeTab === 'warroom' || activeTab === 'studio') &&
          (projectError ? (
            <div className="space-y-4">
              <h1>{activeTab === 'warroom' ? 'Research' : 'Script'}</h1>
              <Alert>Could not open the project: {projectError}</Alert>
              <div className="flex flex-wrap gap-3">
                <button className="btn" onClick={() => window.location.reload()}>Try again</button>
                <button className="btn" onClick={() => { setActiveProjectId(null); setActiveTab('radar'); }}>Go to News</button>
              </div>
            </div>
          ) : !activeProject ? (
            activeProjectId || !projectsLoaded ? (
              <Skeleton label="Loading project" />
            ) : (
              <div>
                <h1>{activeTab === 'warroom' ? 'Research' : 'Script'}</h1>
                <Empty title="No project yet">
                  <p>Pick a story to research, or start from your own topic.</p>
                  <div className="flex flex-wrap gap-3">
                    <button className="btn btn-primary" onClick={() => setActiveTab('radar')}>Discover stories</button>
                    <button className="btn" onClick={context.onNewProject}>New project</button>
                  </div>
                </Empty>
              </div>
            )
          ) : activeTab === 'warroom' ? (
            <Research
              {...context}
              project={activeProject}
              onRefresh={handleRefreshDossier}
              isRefreshing={isRefreshingDossier}
              onWriteScript={() => setActiveTab('studio')}
              onFindDisagreements={handleFindContradictions}
              isFinding={isFindingContradictions}
            />
          ) : (
            <ScriptScreen
              key={activeProject.id}
              exportAsked={exportAsked}
              onExportShown={() => setExportAsked(false)}
              {...context}
              project={activeProject}
              onRefreshOutline={handleRefreshOutline}
              isGeneratingOutline={isGeneratingOutline}
              onSelectAngle={handleSelectAngle}
              onUpdateDuration={handleUpdateDuration}
              onUpdateLanguage={handleUpdateLanguage}
            />
          ))}
      </main>
      <footer className="max-w-7xl mx-auto px-4 sm:px-8 py-6 meta">
        <a href="/docs" target="_blank" rel="noreferrer" className="link">API docs</a>
      </footer>
      </div>

      {newProjectOpen && <NewProjectDialog initialTitle={investigationTitle} onCreate={handleNewProject} onClose={() => { setNewProjectOpen(false); setInvestigationTitle(''); }} />}
      {confirmDialog}
      <Toast toasts={toasts} onDismiss={removeToast} />
    </div>
    </IsAdmin.Provider>
  );
};

export default App;
