"use strict";
class LocalMemoryMap {
  constructor(canvas, onSelect) {
    this.canvas=canvas;this.ctx=canvas.getContext("2d");this.onSelect=onSelect;
    this.records=[];this.shapes=[];this.stateLines=[];this.cities=[];this.loaded=false;this.loading=false;
    this.zoom=1;this.center=[0,0];this.clusters=[];this.selection=new Set();
    this.drag=null;this.moved=false;
    new ResizeObserver(()=>this.draw()).observe(canvas);
    canvas.addEventListener("pointerdown",e=>{
      if(e.button!==0)return;this.drag={x:e.clientX,y:e.clientY,center:[...this.center]};this.moved=false;canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener("pointermove",e=>{
      if(!this.drag)return;const dx=e.clientX-this.drag.x,dy=e.clientY-this.drag.y;
      if(Math.hypot(dx,dy)>4)this.moved=true;
      const scale=this.scale();if(!scale)return;
      this.center=[Math.max(-180,Math.min(180,this.drag.center[0]-dx/scale)),Math.max(-90,Math.min(90,this.drag.center[1]+dy/scale))];this.draw();
    });
    canvas.addEventListener("pointerup",e=>{
      if(!this.drag)return;this.drag=null;
      if(this.moved)return;
      const r=canvas.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;
      const hits=this.clusters.filter(c=>Math.hypot(c.x-x,c.y-y)<=c.radius+5).sort((a,b)=>Math.hypot(a.x-x,a.y-y)-Math.hypot(b.x-x,b.y-y));
      if(hits[0])this.onSelect(hits[0].ids);
    });
    canvas.addEventListener("pointercancel",()=>{this.drag=null;});
    canvas.addEventListener("wheel",e=>{e.preventDefault();const r=canvas.getBoundingClientRect();this.changeZoom(e.deltaY<0?1.22:1/1.22,e.clientX-r.left,e.clientY-r.top);},{passive:false});
  }
  async load(){
    if(this.loaded||this.loading)return;this.loading=true;
    const read=async(path)=>{const res=await fetch(path);if(!res.ok)return null;return res.json();};
    const [countries,states,cities]=await Promise.allSettled([
      read("/maps/countries.geojson"),read("/maps/states.geojson"),read("/maps/cities.geojson")
    ]);
    if(countries.status==="fulfilled"&&countries.value){
      for(const f of countries.value.features||[]){
        const g=f.geometry;if(!g)continue;
        if(g.type==="Polygon")this.shapes.push(g.coordinates);
        else if(g.type==="MultiPolygon")this.shapes.push(...g.coordinates);
      }
    }
    if(states.status==="fulfilled"&&states.value){
      for(const f of states.value.features||[]){
        const g=f.geometry;if(!g)continue;
        const lines=g.type==="LineString"?[g.coordinates]:g.type==="MultiLineString"?g.coordinates:[];
        for(const points of lines){
          if(!points||points.length<2)continue;
          let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
          for(const [x,y] of points){minX=Math.min(minX,x);minY=Math.min(minY,y);maxX=Math.max(maxX,x);maxY=Math.max(maxY,y);}
          this.stateLines.push({points,minX,minY,maxX,maxY});
        }
      }
    }
    if(cities.status==="fulfilled"&&cities.value){
      for(const f of cities.value.features||[]){
        const g=f.geometry,p=f.properties||{};
        if(g?.type!=="Point"||!g.coordinates)continue;
        const name=p.name||p.NAME||p.nameascii;
        if(!name)continue;
        const [lon,lat]=g.coordinates;
        const pop=Number(p.pop_max??p.POP_MAX??0);
        this.cities.push({name,lon,lat,pop,capital:Number(p.adm0cap??p.ADM0CAP??0)===1,rank:Number(p.scalerank??p.SCALERANK??10)});
      }
      this.cities.sort((a,b)=>(b.capital-a.capital)*2000000+b.pop-a.pop||a.rank-b.rank);
    }
    this.loaded=true;this.loading=false;this.draw();
  }
  drawStates(ctx,w,h,light){
    if(this.zoom<2.5||!this.stateLines.length)return;
    const scale=this.scale(),west=this.center[0]-w/(2*scale),east=this.center[0]+w/(2*scale),
      south=this.center[1]-h/(2*scale),north=this.center[1]+h/(2*scale);
    ctx.strokeStyle=light?"#829b88":"#789083";ctx.lineWidth=this.zoom<6?.7:1;
    for(const line of this.stateLines){
      if(line.maxX<west||line.minX>east||line.maxY<south||line.minY>north)continue;
      ctx.beginPath();let previous=null;
      for(const point of line.points){
        const [lon,lat]=point,p=this.project(lon,lat);
        if(previous===null||Math.abs(lon-previous)>180)ctx.moveTo(...p);else ctx.lineTo(...p);
        previous=lon;
      }
      ctx.stroke();
    }
  }
  drawCities(ctx,w,h,light,clusters){
    if(this.zoom<1.8||!this.cities.length)return;
    const minimum=this.zoom<3?3000000:this.zoom<5?1000000:this.zoom<9?250000:this.zoom<16?100000:this.zoom<30?35000:this.zoom<55?10000:0;
    const boxes=[];
    for(const c of clusters)boxes.push([c.x-c.radius-3,c.y-c.radius-3,c.x+c.radius+3,c.y+c.radius+3]);
    ctx.font=(this.zoom>=9?"11":"10")+"px system-ui";
    ctx.textBaseline="middle";
    const collides=(a,b)=>a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1];
    let shown=0;
    for(const c of this.cities){
      if(c.pop<minimum&&!(c.capital&&this.zoom>=3))continue;
      const [x,y]=this.project(c.lon,c.lat);if(x<5||x>w-5||y<5||y>h-22)continue;
      const size=c.pop>=1000000?2.7:2,tw=ctx.measureText(c.name).width;
      // Labels prefer the right side, then the left, then above. Avoid memory markers and other labels.
      const choices=[
        {x:x+6,y,align:"left",box:[x+3,y-8,x+9+tw,y+8]},
        {x:x-6,y,align:"right",box:[x-9-tw,y-8,x-3,y+8]},
        {x,y:y-10,align:"center",box:[x-tw/2-3,y-18,x+tw/2+3,y-2]}
      ];
      const choice=choices.find(q=>q.box[0]>=2&&q.box[2]<=w-2&&q.box[1]>=2&&q.box[3]<=h-20&&!boxes.some(b=>collides(q.box,b)));
      if(!choice)continue;
      boxes.push(choice.box);
      ctx.beginPath();ctx.arc(x,y,size,0,Math.PI*2);ctx.fillStyle=light?"#354c55":"#a9bec5";ctx.fill();
      ctx.textAlign=choice.align;ctx.lineWidth=2.8;ctx.strokeStyle=light?"#dce8ee":"#17232c";
      ctx.strokeText(c.name,choice.x,choice.y);ctx.fillStyle=light?"#2e424b":"#dce9ec";ctx.fillText(c.name,choice.x,choice.y);
      if(++shown>180)break;
    }
  }
  setRecords(records,selection=new Set()){this.records=records;this.selection=selection;this.draw();}
  scale(){return Math.min(this.canvas.clientWidth/360,this.canvas.clientHeight/180)*this.zoom;}
  project(lon,lat){const s=this.scale();return [this.canvas.clientWidth/2+(lon-this.center[0])*s,this.canvas.clientHeight/2-(lat-this.center[1])*s];}
  changeZoom(factor,x=this.canvas.clientWidth/2,y=this.canvas.clientHeight/2){
    const old=this.scale();if(!old)return;
    const lon=this.center[0]+(x-this.canvas.clientWidth/2)/old,lat=this.center[1]-(y-this.canvas.clientHeight/2)/old;
    this.zoom=Math.min(90,Math.max(1,this.zoom*factor));
    const s=this.scale();this.center=[Math.max(-180,Math.min(180,lon-(x-this.canvas.clientWidth/2)/s)),Math.max(-90,Math.min(90,lat+(y-this.canvas.clientHeight/2)/s))];this.draw();
  }
  reset(){this.zoom=1;this.center=[0,0];this.draw();}
  draw(){
    const w=this.canvas.clientWidth,h=this.canvas.clientHeight;if(!w||!h)return;
    const dpr=Math.min(2,window.devicePixelRatio||1);
    this.canvas.width=Math.round(w*dpr);this.canvas.height=Math.round(h*dpr);const ctx=this.ctx;ctx.scale(dpr,dpr);
    const light=document.documentElement.classList.contains("light");ctx.fillStyle=light?"#dce8ee":"#17232c";ctx.fillRect(0,0,w,h);
    ctx.strokeStyle=light?"#c3d4dc":"#293a44";ctx.lineWidth=1;
    const grid=this.zoom<3?30:this.zoom<10?10:2;
    for(let lon=-180;lon<=180;lon+=grid){const a=this.project(lon,-90),b=this.project(lon,90);ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();}
    for(let lat=-90;lat<=90;lat+=grid){const a=this.project(-180,lat),b=this.project(180,lat);ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();}
    ctx.fillStyle=light?"#c0d0b8":"#34483f";ctx.strokeStyle=light?"#9bae9e":"#557065";ctx.lineWidth=.6;
    for(const polygon of this.shapes){
      ctx.beginPath();
      for(const ring of polygon){
        for(let i=0;i<ring.length;i++){const p=this.project(...ring[i]);i?ctx.lineTo(...p):ctx.moveTo(...p);}
        ctx.closePath();
      }
      ctx.fill("evenodd");ctx.stroke();
    }
    this.drawStates(ctx,w,h,light);
    const bins=new Map(),cell=38;
    for(const r of this.records){
      const [x,y]=this.project(r.lon,r.lat);if(x < -25||x>w+25||y< -25||y>h+25)continue;
      const key=Math.round(x/cell)+","+Math.round(y/cell);
      const c=bins.get(key)||{x:0,y:0,ids:[]};c.x+=x;c.y+=y;c.ids.push(r.id);bins.set(key,c);
    }
    this.clusters=[];
    for(const c of bins.values()){
      const n=c.ids.length;c.x/=n;c.y/=n;c.radius=n===1?6:Math.min(22,10+Math.log10(n)*4);
      this.clusters.push(c);
    }
    this.drawCities(ctx,w,h,light,this.clusters);
    for(const c of this.clusters){
      const n=c.ids.length;
      const chosen=c.ids.some(id=>this.selection.has(id));
      ctx.fillStyle=chosen?"#f9ab62":light?"#5a7e33":"#d0f17d";ctx.strokeStyle=light?"#fff":"#152119";ctx.lineWidth=2;
      ctx.beginPath();ctx.arc(c.x,c.y,c.radius,0,Math.PI*2);ctx.fill();ctx.stroke();
      if(n>1){ctx.fillStyle=light?"white":"#17210b";ctx.font="700 11px system-ui";ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillText(String(n),c.x,c.y);}
    }
    ctx.font="12px system-ui";ctx.fillStyle=light?"#425d60":"#adc0c5";ctx.textAlign="left";ctx.textBaseline="bottom";
    ctx.fillText("Made with Natural Earth · state lines and cities appear as you zoom in",10,h-9);
  }
}
window.LocalMemoryMap=LocalMemoryMap;
