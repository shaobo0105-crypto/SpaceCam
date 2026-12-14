import {reduced} from './brand.js';
import './motion.css';

const edit='input,textarea,[contenteditable=true],select';
const copy=edit+',.error,.scan-report,.toast,.monitor,#upload-error';
const order=['home','scan','tasks','task','spaces','settings','view'];
const ease='cubic-bezier(.18,.78,.2,1)';
let active, generation=0;
let previousPage;
const nameFor=id=>'cover-'+id;

export function interactions(){
  document.addEventListener('keydown',e=>{
    if(!(e.ctrlKey||e.metaKey)||e.key.toLowerCase()!=='a'||e.target.closest(edit))return;
    e.preventDefault();
    const selection=getSelection();
    const block=selection.anchorNode?.parentElement?.closest(copy);
    if(block&&block.isConnected&&!selection.isCollapsed)selection.selectAllChildren(block);
    else selection.removeAllRanges();
  });
  document.addEventListener('selectstart',e=>{
    const el=e.target.nodeType===Node.TEXT_NODE?e.target.parentElement:e.target;
    if(!el.closest?.(copy))e.preventDefault();
  });
  document.addEventListener('dragstart',e=>{
    if(e.target.closest?.('a,img')&&!e.target.closest(copy))e.preventDefault();
  });
  const nav=document.querySelector('header nav');
  const pill=document.createElement('i');
  pill.className='glider';pill.ariaHidden='true';nav.prepend(pill);
  function position(){
    const link=nav.querySelector('a.active');
    pill.style.opacity=link?'1':'0';
    if(!link)return;
    pill.style.width=link.offsetWidth+'px';
    pill.style.transform='translateX('+link.offsetLeft+'px)';
  }
  new ResizeObserver(position).observe(nav);
  new MutationObserver(position).observe(nav,{attributes:true,subtree:true,attributeFilter:['class']});
  const preference=matchMedia('(prefers-reduced-motion: reduce)');
  const sync=()=>document.documentElement.classList.toggle('still',reduced());
  sync();
  document.addEventListener('change',e=>{if(e.target.id==='reduce')sync()});
  preference.addEventListener('change',sync);

  let card;
  document.addEventListener('pointermove',e=>{
    const current=e.target.closest('.card,.levels label,.intro-copy .button');
    if(current!==card){
      card?.classList.remove('lit');card=current;
    }
    if(!card||e.pointerType==='touch'||reduced())return;
    const bounds=card.getBoundingClientRect();
    const x=(e.clientX-bounds.left)/bounds.width,y=(e.clientY-bounds.top)/bounds.height;
    card.style.setProperty('--spotX',x*100+'%');
    card.style.setProperty('--spotY',y*100+'%');
    card.style.setProperty('--driftX',(x-.5)*-12+'px');
    card.style.setProperty('--driftY',(y-.5)*-10+'px');
    card.classList.add('lit');
  },{passive:true});
  const clear=()=>{card?.classList.remove('lit');card=null};
  document.documentElement.addEventListener('pointerleave',clear);
  document.addEventListener('focusin',e=>{
    if(!e.target.closest(edit)&&!e.target.closest(copy))getSelection()?.removeAllRanges();
  });
  addEventListener('blur',clear);addEventListener('hashchange',clear);
}

// The hover image is cloned only after decoding. A late response must never
// replace the cover under a newer pointer, even during rapid keyboard navigation.
export function showcase(root){
  const hero=root.querySelector('.intro-copy'), strip=root.querySelector('.recent');
  const deck=document.createElement('div');
  deck.className='showcase';deck.ariaHidden='true';hero.append(deck);
  let requested,current,index=0,rev=0,cancel;
  function clear(){
    requested=null;rev++;
    clearTimeout(cancel);
    cancel=setTimeout(()=>{
      deck.classList.remove('visible');current=null;
      deck.replaceChildren(...Array.from(deck.children).slice(-1));
    },180);
  }
  async function preview(target){
    if(!target||!strip.contains(target)||innerWidth<=740)return;
    const img=target.querySelector('img');
    if(!img){clear();return}
    clearTimeout(cancel);
    if(requested===img)return;
    requested=img;
    const token=++rev;
    if(current===img)return;
    try{await img.decode()}catch{if(token===rev)clear();return}
    if(token!==rev||!target.isConnected||!deck.isConnected)return;
    const n=[...strip.querySelectorAll('.card')].indexOf(target);
    const direction=n<index?-1:1;
    index=n;
    const frame=document.createElement('div'), photo=img.cloneNode(false);
    photo.loading='eager';photo.style.viewTransitionName='none';photo.removeAttribute('id');
    frame.append(photo);
    const old=deck.lastElementChild;
    if(deck.childElementCount>1)deck.firstElementChild.remove();
    deck.append(frame);deck.classList.add('visible');
    if(!reduced()){
      frame.animate([{opacity:0,transform:'translateX('+direction*5+'%) scale(1.09)',filter:'blur(7px)'},
        {opacity:1,transform:'translateX(0) scale(1)',filter:'blur(0px)'}],{duration:660,easing:ease});
      if(old)old.animate([{opacity:getComputedStyle(old).opacity},{opacity:0,transform:'translateX('+direction*-4+'%) scale(.98)'}],
        {duration:420,easing:ease,fill:'forwards'}).finished.then(()=>old.remove(),()=>{});
    }else old?.remove();
    current=img;
  }
  strip.addEventListener('pointerover',e=>{if(e.pointerType!=='touch')preview(e.target.closest('.card'))});
  strip.addEventListener('focusin',e=>preview(e.target.closest('.card')));
  strip.addEventListener('pointerleave',clear);
  strip.addEventListener('pointerout',e=>{
    if(e.target.closest('.card')&&!e.relatedTarget?.closest?.('.card'))clear();
  });
  strip.addEventListener('focusout',clear);
  return ()=>{clearTimeout(cancel);rev++};
}

export function tagCover(element,id){
  if(!element)return;
  element.style.viewTransitionName=nameFor(id);
  element.draggable=false;
}

export function changePage(page,render){
  const token=++generation;
  active?.skipTransition();
  const from=previousPage;
  previousPage=page;
  const root=document.documentElement;
  root.dataset.direction=order.indexOf(page)<order.indexOf(from)?'back':'forward';
  if(!from||reduced()||document.hidden||from===page)return render();
  if(!document.startViewTransition){
    return render().then(()=>{
      if(token===generation)document.getElementById('app').animate(
        [{opacity:.25,transform:'translateY(14px)'},{opacity:1,transform:'none'}],{duration:330,easing:ease});
    });
  }
  // Capture the departing page before the viewer releases its WebGL context.
  // Keep the transition short even when the backend or model loader is slow.
  let timer;
  const transition=document.startViewTransition(async()=>{
    if(token!==generation)return;
    timer=setTimeout(()=>transition.skipTransition(),360);
    try{await render()}finally{clearTimeout(timer)}
  });
  active=transition;
  transition.ready.catch(()=>{});
  transition.finished.finally(()=>{if(active===transition)active=null}).catch(console.error);
}
