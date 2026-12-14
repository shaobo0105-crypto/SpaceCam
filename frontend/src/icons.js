const d={
plus:'M5 12H19M12 5V19',upload:'M12 16V3M6 9l6-6 6 6M3 15v4q0 2 2 2h14q2 0 2-2v-4',
home:'M3 10l9-8 9 8v10a1 1 0 0 1-1 1h-5v-8H9v8H4a1 1 0 0 1-1-1Z',
grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
task:'M8 6h13M8 12h13M8 18h13M3 5h1v1H3zM3 11h1v1H3zM3 17h1v1H3z',
settings:'M9 3l.8-1h4.4l.8 2.3 2.2 1.3 2.4-.4 2.2 3.9-1.6 1.8v2.4l1.6 1.8-2.2 3.8-2.4-.4-2.2 1.2-.8 2.3H9.8L9 19.7l-2.2-1.2-2.4.4-2.2-3.8 1.6-1.8v-2.4L2.2 9l2.2-3.8 2.4.4L9 4.3zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
right:'M4 12h16m-7-7 7 7-7 7',left:'M20 12H4m7-7-7 7 7 7',next:'M9 6l6 6-6 6',
full:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',dots:'M5 12h.5M12 12h.5M19 12h.5',
clock:'M12 2A10 10 0 1 1 2 12 10 10 0 0 1 12 2M12 6v6l4 2',
cube:'M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10',
star:'M12 2l3.2 6.5 7.1 1-5.1 5 .9 7-6.1-3.2L5.7 21.5l1.1-7-5.1-5 7.1-1z',
chip:'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
pulse:'M1 12h6l3-9 4 18 3-9h6',eye:'M2 12Q12-4 22 12 12 28 2 12M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0'}
export function icon(k,w=20){return '<svg width="'+w+'" height="'+w+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="'+(k==='dots'?3.5:1.7)+'" stroke-linecap="round" stroke-linejoin="round"><path d="'+d[k]+'"/></svg>'}
