import { useState } from 'react';
import { compareEvents, type Evidence, type Investigation } from './financial-evidence';

const tabs = ['Timeline','Flow links','Exposure'] as const;

export function FinancialTimeline({rows,links,select}: {
  rows: Evidence[]; links: Investigation['lineage']; select: (id:string) => void;
}) {
  const [tab, setTab] = useState<typeof tabs[number]>('Timeline');
  if (!rows.length) return null;
  const events = [...rows].sort(compareEvents);
  const providers = Array.from(new Set(events.map(e=>e.provider)));
  const positions = new Map(events.map((e,i) => [e.id,{
    row:e, x:145 + i*26, y:26+providers.indexOf(e.provider)*36,
  }]));
  const visible = (links ?? []).filter(l => positions.has(l.first) && positions.has(l.second));
  const width = Math.max(320,events.length*26+150);
  const height = providers.length*36+18;
  return <details className="rounded border border-border-default p-2 text-xs space-y-2">
    <summary className="cursor-pointer font-semibold">Explore activity across sources</summary>
    <div className="flex gap-1 flex-wrap">
      {tabs.map(t=><button key={t} type="button" aria-pressed={tab===t} onClick={()=>setTab(t)}
        className={'px-2 py-1 rounded border border-border-default '+(t===tab?'bg-surface-base font-semibold':'')}>{t}</button>)}
    </div>
    <div className="overflow-auto max-h-60 space-y-2">
      {tab==='Timeline' && <>
        <p>Oldest to newest by event order. Select a dot to focus the graph. Solid lines link prior receipts and corrections. Dashes mark a shared reference.</p>
        <svg width={width} height={height} role="group" aria-label="Receipt timeline by provider">
          {providers.map((provider,i)=><g key={provider}>
            <text x="4" y={30+i*36} fill="currentColor" fontSize="11">{provider.slice(0,19)}<title>{provider}</title></text>
            <line x1="128" x2={width-6} y1={26+i*36} y2={26+i*36} stroke="currentColor" opacity=".2"/>
          </g>)}
          {visible.map(l=>{
            const a=positions.get(l.first)!, b=positions.get(l.second)!;
            return <path key={l.first+l.second} d={'M'+a.x+' '+a.y+' Q'+(a.x+b.x)/2+' '+(Math.min(a.y,b.y)-20)+' '+b.x+' '+b.y}
              fill="none" stroke={l.reversal?'#f59e0b':'currentColor'} strokeWidth="1.5" opacity=".6"
              strokeDasharray={l.kind==='shared_reference'?'4 3':undefined}/>;
          })}
          {Array.from(positions.values(),({row,x,y})=>{
            const title=[row.provider,row.activity,row.stage,row.observed_at].filter(Boolean).join(' · ');
            return <circle key={row.id} cx={x} cy={y} r="8" tabIndex={0} role="button" aria-label={title}
              className="cursor-pointer" fill={row.conflicting?'#ef476f':row.public_sample?'#38bdf8':'#14b8a6'}
              onClick={()=>select(row.id)} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(row.id);}}}>
              <title>{title}</title>
            </circle>;
          })}
        </svg>
        <p>Blue · public context　 Teal · private report　 Pink · conflicting report</p>
      </>}
      {tab==='Flow links' && <>
        <p>Only visible receipts sharing an actor and an explicit reference. A link alone cannot establish movement or authorization.</p>
        {!visible.length && <p>No linked receipts in this view.</p>}
        {visible.map(l=><div key={l.first+l.second} className="border-t border-border-default py-2">
          <div className="flex flex-wrap gap-2 items-center">
            {[l.first,l.second].map((id,i)=>{
              const row=positions.get(id)!.row;
              return <span key={id}>{i===1 && (l.kind==='shared_reference'?' ↔ ':' → ')}
                <button type="button" className="underline" onClick={()=>select(id)}>{row.provider} · {row.stage || row.activity} · {id.slice(0,8)}</button>
              </span>;
            })}
          </div>
          <p>{l.kind.replace('_',' ')} · {l.basis.replace('_',' ')} {l.reversal && '· reversal or removal'}</p>
        </div>)}
      </>}
      {tab==='Exposure' && <>
        <p>Share of visible reports by platform. Counts do not measure assets held or capital at risk.</p>
        {providers.map(provider=>{
          const group=rows.filter(r=>r.provider===provider);
          const actors=new Set(group.flatMap(r=>r.participants.map(p=>p.id)));
          const instruments=Array.from(new Set(group.map(r=>r.dimensions.instrument).filter(Boolean)));
          return <div key={provider} className="break-words">
            <p><strong>{provider}</strong> · {group.length}/{rows.length} reports · {actors.size} actors · {instruments.join(', ')}</p>
            <progress className="w-full" aria-label={provider+' report share'} max={rows.length} value={group.length}/>
          </div>;
        })}
      </>}
    </div>
  </details>;
}
