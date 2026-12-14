// A mapper count is the candidate's ordinal. COLMAP can retry the same
// ordinal with another image, so only the preceding views are confirmed.
export function mappingSample(log) {
  const latest = log.split(/(?:colmap(?:\.exe)?\s+\w+ --database_path|^=== |Finding good initial image pair)/m).pop();
  const rows = [...latest.matchAll(/^I(\d{8}) (\d\d):(\d\d):([\d.]+)\s+(\d+) .*?\] Registering image #\d+ \((\d+)\)/gm)];
  if (!rows.length) return null;
  const current = rows.at(-1);
  const header = [...log.matchAll(/(\d+) database_cache\.cc:\d+\]\s+(\d+) in [\d.]+s \(connected \d+\)/g)].at(-1);
  const samples = [];
  for (const [,day,hour,minute,second,process,number] of rows) {
    if (process !== current[5]) continue;
    const value = Number(number) - 1;
    if (value < samples.at(-1)?.value) samples.length = 0;
    if (value === samples.at(-1)?.value) continue;
    const time = Date.UTC(+day.slice(0,4), +day.slice(4,6)-1, +day.slice(6), +hour, +minute, +second);
    samples.push({value,time});
  }
  return {
    process:current[5],
    total:header?.[1] === current[5] ? Number(header[2]) : null,
    samples:samples.slice(-21),
    optimizing:latest.lastIndexOf('Global bundle adjustment') > current.index
  };
}

function duration(seconds) {
  if (seconds < 60) return '约 ' + Math.max(1,Math.ceil(seconds)) + ' 秒';
  return '约 ' + Math.ceil(seconds/60) + ' 分钟';
}

export function livePanel(samples, total, training, stale) {
  const first = samples[0], last = samples.at(-1);
  const elapsed = (last.time-first.time)/1000;
  const rate = elapsed >= 5 && !stale ? (last.value-first.value)/elapsed : 0;
  const speed = rate ? (rate*(training ? 1 : 60)).toFixed(1) + (training ? ' 步/秒' : ' 帧/分') : '采样中';
  const eta = rate && total > last.value ? duration((total-last.value)/rate) : '估算中';
  const ratio = total ? ' / ' + total : '';
  return '<div class="live-stats"><span>' + (training ? '训练步数' : '当前片段已定位') +
    '<strong>' + last.value + ratio + '</strong></span><span>近期速度<strong>' + speed +
    '</strong></span><span>本阶段预计剩余<strong>' + eta + '</strong></span></div>';
}

export function taskMetrics(path) {
  let training = [], previousTotal, mapper, total, lastFrame, changed;
  return async project => {
    const now = performance.now();
    if (project.status === 'training') {
      const steps = project.detail?.match(/(\d+)\s*\/\s*(\d+)\s*步/);
      if (!steps) return '';
      const value = Number(steps[1]);
      if (previousTotal !== steps[2] || value < training.at(-1)?.value) training = [];
      previousTotal = steps[2];
      if (value !== training.at(-1)?.value) training.push({value,time:now});
      training = training.slice(-16);
      return livePanel(training, Number(steps[2]), true, now-training.at(-1).time > 30000);
    }
    training = [];
    if (project.status !== 'colmap' || !/估计相机位姿|尝试定位/.test(project.detail)) return '';
    // Only read the local task log during mapping. Older desktop services
    // already support byte ranges, including jobs started before this update.
    try {
      const response = await fetch(path+'/log', {
        headers:{Range:total ? 'bytes=-24576' : 'bytes=-262144'},
        cache:'no-store',signal:AbortSignal.timeout(1200)
      });
      if (response.status !== 206) return '';
      const result = mappingSample(await response.text());
      if (!result) return '';
      if (mapper !== result.process) {
        mapper = result.process;
        total = null;
        lastFrame = null;
      }
      total = result.total || total;
      const value = result.samples.at(-1).value;
      if (value !== lastFrame) {
        lastFrame = value;
        changed = now;
      }
      project.detail = result.optimizing ? '正在全局优化相机位姿' : '正在尝试定位第 ' + (value+1) + ' 帧';
      return livePanel(result.samples,total,false,now-changed > 45000);
    } catch {
      return '';
    }
  };
}
