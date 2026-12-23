/** Select an unrecorded, unblocked scene in actual cut order, without auto-advancing. */
export interface RecordingScene { number: number; recorded: boolean; blocked: boolean }

export function nextRecordingScene(scenes: readonly RecordingScene[], current: number): number | undefined {
  const index = scenes.findIndex(scene => scene.number === current);
  const ordered = [...scenes.slice(index + 1), ...scenes.slice(0, index + 1)];
  return ordered.find(scene => scene.number !== current && !scene.recorded && !scene.blocked)?.number;
}
