/* Pure functions shared by the offline editor and its CLI compatibility tests. */
const PickMath = (() => {
  "use strict";
  const modes = ["points","interval","curve","scatter","bar"];
  const finite = Number.isFinite;
  const parse = s => {
    const t=String(s).trim().replaceAll("−","-");
    if(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?$/.test(t))return NaN;
    const n=Number(t);
    if(!finite(n))return NaN;
    return n===0 && /[1-9]/.test(t.split(/e/i)[0]) ? NaN : n;
  };
  const avg = a => a.reduce((s,t)=>s+t,0)/a.length;
  function fit(items,axis,scale){
    const part=items.filter(t=>t.kind===axis);
    const ticks=part.filter(t=>!t.check).sort((a,b)=>a[axis]-b[axis]);
    const checks=part.filter(t=>t.check);
    const project=scale==="log"?Math.log:n=>n;
    const unproject=scale==="log"?Math.exp:n=>n;
    if(part.some(t=>!finite(t.value)||!finite(t[axis])))return {error:"badNumber"};
    if(part.some(t=>scale==="log" && t.value<=0))return {error:"positive"};
    if(new Set(part.map(t=>t[axis])).size!==part.length || new Set(part.map(t=>t.value)).size!==part.length)
      return {error:"distinct"};
    if(ticks.length<2)return {error:"needTicks"};
    const px=ticks.map(t=>t[axis]), z=ticks.map(t=>project(t.value));
    const ascending=z[1]>z[0];
    if(z.some((v,i)=>i>0 && (ascending?v<=z[i-1]:v>=z[i-1])))return {error:"order"};
    // Regress observed pixel positions on label values, as in calibrate_axes().
    const mz=avg(z),mx=avg(px);
    const slope=z.reduce((a,v,i)=>a+(v-mz)*(px[i]-mx),0)/z.reduce((a,v)=>a+(v-mz)**2,0);
    if(!finite(slope)||slope===0)return {error:"badNumber"};
    const valueAt=p=>unproject(mz+(p-mx)/slope);
    const residual=Math.max(...part.map(t=>Math.abs(mx+(project(t.value)-mz)*slope-t[axis])));
    if(!finite(residual)||!px.every(p=>finite(valueAt(p))))return {error:"badNumber"};
    if(residual>2+1e-9)return {error:"residual",residual};
    const pairs=list=>list.map(t=>[t[axis],t.value]);
    return {ticks:pairs(ticks),checks:pairs(checks),residual,valueAt,
      outside:p=>p<px[0]||p>px[px.length-1],weak:ticks.length===2&&!checks.length};
  }
  function problem(t,mode,orientation,size){
    if(!t||![t.x,t.y].every(finite)||t.x<0||t.x>=size[0]||t.y<0||t.y>=size[1])return "offImage";
    const allowed=names=>Object.keys(t).every(k=>["x","y","kind",...names].includes(k));
    if(t.kind==="x"||t.kind==="y")
      return !allowed(["value","check"])||!finite(t.value)||typeof t.check!=="boolean"?"badNumber":null;
    if(t.kind!=="data"||typeof t.label!=="string"||!t.label.trim())return "badMark";
    const fields=mode==="interval"?["start","end"]:mode==="points"?[]:["color"];
    if(!allowed(["label",...fields]))return "badMark";
    if(mode==="interval"){
      const h=orientation==="horizontal",center=h?t.x:t.y;
      const ends=[t.start,t.end].filter(n=>n!=null);
      if(!ends.length)return "needEnd";
      if(ends.some(e=>!finite(e)||e<0||e>=size[h?0:1]))return "offImage";
      if(ends.length===1 && ends[0]===center)return "sameEnd";
      if(ends.length===2 && (ends[0]===ends[1]||Math.min(...ends)>center||Math.max(...ends)<center))
        return "bracket";
    }else if(mode!=="points"){
      if(!Array.isArray(t.color)||t.color.length!==3||t.color.some(c=>!Number.isInteger(c)||c<0||c>255))
        return "badMark";
    }
    return null;
  }
  function validState(s,id){
    if(!s || typeof s!=="object" || Array.isArray(s) ||
      Object.keys(s).some(k=>!["mode","orientation","baseline","x","y","xUnit","yUnit","items"].includes(k)) ||
      !modes.includes(s.mode) || !["horizontal","vertical"].includes(s.orientation) ||
      !["linear","log"].includes(s.x) || !["linear","log"].includes(s.y) ||
      ![s.xUnit,s.yUnit,s.baseline].every(v=>typeof v==="string") || !Array.isArray(s.items))return false;
    return s.items.every(t=>!problem(t,s.mode,s.orientation,id.image_size));
  }
  function job(state,id){
    if(!validState(state,id))throw Error("badMark");
    const calibration={};
    for(const a of ["x","y"]){
      const result=fit(state.items,a,state[a]);
      if(result.error)throw Error(result.error);
      calibration[a+"_scale"]=state[a];
      calibration[a+"_ticks"]=result.ticks;
      if(result.checks.length)calibration[a+"_check_ticks"]=result.checks;
    }
    const mode=state.mode,rows=state.items.filter(t=>t.kind==="data");
    if(!rows.length)throw Error("needData");
    const cfg={calibration,source_check:{chart_type:mode,image_size:id.image_size,rgb_sha256:id.rgb_sha256},
      metadata:{x_unit:state.xUnit,y_unit:state.yUnit}};
    if(mode==="points"||mode==="interval"){
      const points=rows.map(t=>({label:t.label,x_pixel:t.x,y_pixel:t.y}));
      if(mode==="interval"){
        cfg.orientation=state.orientation;
        cfg.pixel_intervals=points.map((pt,i)=>{
          if(rows[i].start!=null)pt.start_pixel=rows[i].start;
          if(rows[i].end!=null)pt.end_pixel=rows[i].end;
          return pt;
        });
      }else cfg.pixel_points=points;
      cfg.expected_count=points.length;
    }else{
      if(new Set(rows.map(t=>t.label)).size!==rows.length)throw Error("duplicateSeries");
      cfg.series_list=rows.map(t=>({name:t.label,color:t.color}));
      if(mode==="bar"){
        cfg.orientation=state.orientation;
        cfg.baseline_data=parse(state.baseline);
        if(!finite(cfg.baseline_data))throw Error("badNumber");
        const axis=state.orientation==="horizontal"?"x":"y";
        if(state[axis]==="log" && cfg.baseline_data<=0)throw Error("positive");
      }
    }
    return cfg;
  }
  function coordinates(t,state,axes){
    if(t.kind!=="data" || axes.x.error || axes.y.error)return null;
    const x=axes.x.valueAt(t.x),y=axes.y.valueAt(t.y);
    if(!finite(x)||!finite(y))return null;
    let outside=axes.x.outside(t.x)||axes.y.outside(t.y);
    if(state.mode==="points")return {x,y,outside};
    if(state.mode!=="interval")return null;
    const a=state.orientation==="horizontal"?"x":"y";
    const estimate=a==="x"?x:y;
    const pixels=[t.start,t.end].filter(finite);
    outside=outside||pixels.some(axes[a].outside);
    const ends=pixels.map(axes[a].valueAt).sort((p,q)=>p-q);
    if(!ends.length||!ends.every(finite))return null;
    if(ends.length===2)return {estimate,low:ends[0],high:ends[1],outside};
    return {estimate,low:ends[0]<estimate?ends[0]:null,high:ends[0]>estimate?ends[0]:null,outside};
  }
  return {parse,fit,problem,validState,job,coordinates};
})();
