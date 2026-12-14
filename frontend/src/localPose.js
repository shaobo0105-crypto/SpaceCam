// A PLY exported by SpaceCam has no camera path. Compare three byte windows
// against local projects without uploading the selected file or trusting its name.
export async function localPose(file, parentSignal) {
  if (!file.size || !['127.0.0.1','localhost','[::1]'].includes(location.hostname)) return null;
  const controller = new AbortController();
  const cancel = () => controller.abort();
  const timeout = setTimeout(cancel, 3000);
  parentSignal.addEventListener('abort', cancel, {once:true});
  const options = {signal:controller.signal, cache:'no-store'};
  try {
    const list = await fetch('/api/projects', options);
    if (!list.ok) return null;
    const size = Math.min(file.size, 4096);
    const last = file.size-size;
    for (const project of await list.json()) {
      if (project.status !== 'complete' || !/^[a-f0-9]{32}$/.test(project.id)) continue;
      const model = file.size === project.model_bytes ? '/model.ply'
        : file.size === project.track_variant?.bytes ? '/track.ply' : null;
      if (!model) continue;
      const base = '/api/projects/'+project.id;
      let same = true;
      for (const offset of new Set([Math.floor(last/2),last,0])) {
        const end = offset+size-1;
        const r = await fetch(base+model, {...options, headers:{Range:'bytes='+offset+'-'+end}});
        if (r.status !== 206 || r.headers.get('content-range') !== 'bytes '+offset+'-'+end+'/'+file.size) {
          await r.body?.cancel();
          same=false;
          break;
        }
        const a = new Uint8Array(await file.slice(offset,end+1).arrayBuffer());
        const b = new Uint8Array(await r.arrayBuffer());
        if (a.length!==size || b.length!==size || !a.every((value, i)=>value===b[i])) {
          same=false;
          break;
        }
      }
      if (!same) continue;
      const response = await fetch(base+'/view.json',options);
      if (!response.ok) continue;
      const pose = await response.json();
      if ([pose.position,pose.forward].every(v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite))
          && Number.isFinite(pose.fov)) return pose;
    }
  } catch { /* Offline and unrecognized models use ordinary framing. */ }
  finally {
    clearTimeout(timeout);
    parentSignal.removeEventListener('abort', cancel);
  }
  return null;
}

