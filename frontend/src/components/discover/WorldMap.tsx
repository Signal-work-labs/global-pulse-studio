import React, { useEffect, useRef, useState } from 'react';
import { MapPlace } from '../../types';
import { api } from '../../api/client';
import { project, scales, spread, VIEWS } from '../../mapLayout';
import { plural } from '../ui';

// One outline per page load; the markers work without it, so a failure only leaves the sea.
let land: Promise<string> | null = null;
const loadLand = () => (land ??= api.getLand().then((g) =>
  g.features.flatMap(({ geometry: { type, coordinates } }) => (type === 'Polygon' ? [coordinates] : coordinates))
    .flat()
    .map((ring: number[][]) => `M${ring.map(([lon, lat]) => `${lon} ${-lat}`).join('L')}Z`)
    .join('')));

interface Props { places: MapPlace[]; selected: string; onSelect: (label: string) => void; }

export const WorldMap: React.FC<Props> = ({ places, selected, onSelect }) => {
  const frame = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [path, setPath] = useState('');
  const [viewName, setViewName] = useState('World');
  const view = VIEWS[viewName];
  const { width, height } = size;

  useEffect(() => {
    let live = true;
    loadLand().then((d) => live && setPath(d)).catch(() => { land = null; });
    const watch = new ResizeObserver(([e]) => setSize({ width: e.contentRect.width, height: e.contentRect.height }));
    watch.observe(frame.current!);
    return () => { live = false; watch.disconnect(); };
  }, []);

  const s = scales(view, width);
  const inView = places
    .map((place) => ({ place, at: project(place.lat, place.lon, view, width, height) }))
    .filter(({ at }) => at.x >= 0 && at.x <= width && at.y >= 0 && at.y <= height);
  const spots = spread(inView.map((m) => m.at), viewName === 'World' ? 34 : 52, width, height);

  return (
    <div className="rounded-lg overflow-hidden border border-line bg-surface">
      <div role="group" aria-label="Map area" className="flex flex-wrap gap-x-4 px-4 border-b border-line">
        {Object.keys(VIEWS).map((name) => (
          <button key={name} aria-pressed={name === viewName} onClick={() => setViewName(name)} className={`min-h-[44px] sm:min-h-[36px] text-sm font-medium focus-visible:-outline-offset-2 ${name === viewName ? 'text-accent underline underline-offset-4' : 'text-muted hover:text-ink'}`}>{name}</button>
        ))}
      </div>
      <div ref={frame} className="on-nav relative aspect-[4/3] lg:aspect-[16/11] bg-nav overflow-hidden">
        {width > 0 && (
          <svg aria-hidden className="absolute inset-0 w-full h-full">
            <g transform={`translate(${width / 2} ${height / 2}) scale(${s.x} ${s.y}) translate(${-view.lon} ${view.lat})`}>
              <path d={path} className="fill-nav-land stroke-nav" strokeWidth={1} vectorEffect="non-scaling-stroke" fillRule="evenodd" />
            </g>
          </svg>
        )}
        {inView.map(({ place }, i) => {
          const on = place.label === selected;
          const strait = place.kind === 'chokepoint';
          return (
            <button
              key={place.label}
              aria-pressed={on}
              aria-label={`${place.label}, ${plural(place.count, 'story').replace('storys', 'stories')}`}
              title={place.label}
              onClick={() => onSelect(on ? '' : place.label)}
              style={{ left: spots[i].x, top: spots[i].y }}
              className="absolute w-8 h-8 -translate-x-1/2 -translate-y-1/2 flex items-center justify-center hover:z-10"
            >
              <span aria-hidden className={`absolute border-2 ${strait ? 'inset-1 rotate-45 rounded-sm' : 'inset-0.5 rounded-full'} ${on ? 'bg-accent border-white' : 'bg-white border-nav'}`} />
              <span aria-hidden className={`relative text-xs font-semibold tabular-nums ${on ? 'text-on-accent' : 'text-nav'}`}>{place.count}</span>
              {/* World view is too crowded for names; the zoomed views have room, except on phones. */}
              {viewName !== 'World' && <span aria-hidden className={`hidden sm:block absolute ${spots[i].y > height - 40 ? 'bottom-full' : 'top-full'} ${spots[i].x < 64 ? 'left-0' : spots[i].x > width - 64 ? 'right-0' : 'left-1/2 -translate-x-1/2'} max-w-[8rem] truncate px-1 rounded bg-nav text-xs text-white pointer-events-none`}>{place.label}</span>}
            </button>
          );
        })}
      </div>
    </div>
  );
};
