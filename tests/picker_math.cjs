/* Standalone check. No npm packages needed. */
"use strict";
const path = require("node:path");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const source=fs.readFileSync(path.join(__dirname,"../graph_digitizer/review/picker-math.js"),"utf8");
const M=vm.runInNewContext(source+"\nPickMath",{});
const t=(x,value,check=false,kind="x")=>({x,y:x,kind,value,check});
const ref={image_size:[300,200],rgb_sha256:"1".repeat(64)};
let count=0;
function close(a,b){
  assert.ok(Number.isFinite(a)&&Math.abs(a-b)<1e-9*Math.max(1,Math.abs(b)),a+" != "+b);
  count++;
}
for(const a of ["x","y"])for(const scale of ["linear","log"])for(const reverse of [false,true]){
  const target=p=>{
    const k=(p-20)/160;
    const u=reverse?1-k:k;
    return scale==="linear"?-30+45*u:10**(4*u-2);
  };
  const marks=[20,70,180,135].map(p=>t(p,target(p),p===135,a));
  const result=M.fit(marks,a,scale);
  assert(!result.error);
  assert.equal(result.ticks.length,3);
  assert.equal(result.checks.length,1);
  close(result.residual,0);
  for(const p of [20,21.5,60,85.15,93,120,155,172.4,180])close(result.valueAt(p),target(p));
  assert(result.outside(19)&&!result.outside(20));
}
assert.equal(M.fit([t(0,0),t(4,1)],"x","log").error,"positive");
assert.equal(M.fit([t(0,1),t(55,5),t(100,4)],"x","linear").error,"order");
assert.equal(M.fit([t(0,1),t(100,4),t(0,3,true)],"x","linear").error,"distinct");
assert.equal(M.fit([t(0,1),t(100,4),t(10,4,true)],"x","linear").error,"distinct");
assert.equal(M.fit([t(0,1),t(100,4),t(17,2,true)],"x","linear").error,"residual");
assert.equal(M.fit([t(0,1),t(100,4),t(50,2,true)],"x","log").residual,0);
assert.equal(M.fit([t(0,0),t(50,1,true)],"x","linear").error,"needTicks");
for(const bad of ["","   ","0x01","2e999","1e-999","true","10%","1,23","1+2"])assert.ok(Number.isNaN(M.parse(bad)));
assert.equal(M.parse("−4.25e-2"),-.0425);
assert.equal(M.parse("0"),0);
const mark={kind:"data",label:"P",x:80,y:50};
const state={mode:"points",orientation:"horizontal",baseline:"0",x:"linear",y:"linear",xUnit:"day",yUnit:"g",
 items:[t(0,0),t(180,3),t(60,1,true),t(0,10,false,"y"),t(100,0,false,"y"),mark]};
const config=M.job(state,ref);
assert(!M.validState({...state,items:[{...mark,color:"not a color"}]},ref));
assert(!M.validState({...state,items:[{...mark,x:300}]},ref));
assert(!M.validState({...state,unexpected:true},ref));
assert.equal(config.pixel_points[0].label,"P");
assert.equal(config.calibration.x_check_ticks[0][0],60);
assert.equal(config.source_check.rgb_sha256,ref.rgb_sha256);
assert.equal(config.expected_count,1);
assert.throws(()=>M.job({...state,mode:"interval"},ref),/badMark/);
for(const direction of ["vertical","horizontal"]){
  const interval={...state,mode:"interval",orientation:direction,items:[...state.items.slice(0,-1),{...mark,start:20}]};
  const single=M.job(interval,ref);
  assert.equal(single.pixel_intervals[0].start_pixel,20);
  assert(!("end_pixel" in single.pixel_intervals[0]));
  assert.equal(M.problem({...mark,start:2,end:10},"interval",direction,[300,200]),"bracket");
  assert.equal(M.problem({...mark,start:direction==="horizontal"?80:50},"interval",direction,[300,200]),"sameEnd");
}
for(const mode of ["curve","scatter","bar"]){
  const sample={...state,mode,items:[...state.items.slice(0,-1),{...mark,color:[1,25,200]}]};
  assert.equal(M.job(sample,ref).series_list[0].color[1],25);
  sample.items.push({...mark,color:[55,10,0]});
  assert.throws(()=>M.job(sample,ref),/duplicateSeries/);
}
const bounds={x:M.fit(state.items,"x","linear"),y:M.fit(state.items,"y","linear")};
const pair=M.coordinates({...mark,start:30,end:80},{...state,mode:"interval",orientation:"vertical"},bounds);
close(pair.estimate,5);close(pair.low,2);close(pair.high,7);
const partial=M.coordinates({...mark,start:70},{...state,mode:"interval",orientation:"vertical"},bounds);
close(partial.low,3);assert.equal(partial.high,null);
assert.equal(M.coordinates({...mark,x:190},state,bounds).outside,true);
console.log(count+" numerical comparisons. Axis, interval, color and invalid-input checks passed.");
