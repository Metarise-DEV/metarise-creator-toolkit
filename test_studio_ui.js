/* Dependency-free DOM-adapter smoke test. Does not replace a real browser test.
   Run: node --test test_studio_ui.js */
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

test("Studio UI routes tools, validates readiness, uploads and downloads an export", async () => {
  const html = fs.readFileSync(path.join(__dirname, "studio.html"), "utf8");
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
  assert.equal(new Set(ids).size, ids.length, "duplicate HTML ids");
  class Element {
    constructor(attrs = {}) {
      Object.assign(this, {hidden:false, disabled:false, value:"", checked:false,
        textContent:"", style:{}, dataset:{}, attributes:{}, events:{}, children:[]}, attrs);
      this.classList = {add(){}, remove(){}, toggle(){}};
    }
    addEventListener(name, callback) { this.events[name] = callback; }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    removeAttribute(name) { delete this.attributes[name]; }
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children=items; }
    pause() {} load() {} click() { return this.events.click?.(); }
  }
  const elements = Object.fromEntries(ids.map(id => [id, new Element()]));
  for (const [id, value] of Object.entries({resolution:"360,640", fps:"30",
      quality:"20", detection:"5", smoothing:"0.35", hold:"1", language:"ar", model:"small",captionStyle:"pop",captionFont:"DejaVu Sans",captionPosition:"bottom",captionSize:"42",captionMargin:"15",burnQuality:"20",clipSourceType:"srt",clipMinimum:"20",clipMaximum:"60",clipCount:"5",productionFraming:"auto",quietThreshold:"-35",quietMinimum:".8",quietPadding:".2",silenceQuality:"20",brollSourceType:"srt",brollCount:"6",brollSeconds:"3",brollGap:"5",brollQuality:"20"}))
    elements[id].value = value;
  const modeButtons = ["reframe","smart","subtitles","burn","clips","production","silence","broll"].map(mode=>new Element({dataset:{mode}}));
  const framingButtons = ["crop","pad"].map(framing=>new Element({dataset:{framing}}));
  const requests = [];
  let selectedResponse = {id:"a".repeat(32),mode:"reframe",status:"done",name:"clip-vertical.mp4",log:"done"};
  const doc = {
    createElement(tag){ return new Element({tagName:tag}); },
    getElementById(id){ assert.ok(elements[id], "Unknown element: "+id); return elements[id]; },
    querySelector(selector){ assert.equal(selector,'meta[name="studio-token"]');return {content:"test-token"}; },
    querySelectorAll(selector){ return selector==="[data-mode]"?modeButtons:framingButtons; }
  };
  const fakeFetch = async (url, options={}) => {
    requests.push([url, options]);
    if(url==="/api/status") return {ok:true,json:async()=>({ffmpeg:true,smart:true,subtitles:true,burn:true,clips:true,production:true,silence:true,broll:true})};
    if(url==="/api/broll-media") return {ok:true,json:async()=>({id:"asset-book",name:"learning-book.png",size:1024})};
    if(url==="/api/captions") return {ok:true,json:async()=>({id:"imported-caption",name:"captions.srt"})};
    if(url==="/api/jobs") return {ok:true,json:async()=>selectedResponse};
    if(url.includes("/output")&&selectedResponse.mode==="broll") return {ok:true,json:async()=>({duration_ms:12000,candidates:[{id:1,start_ms:1500,end_ms:4000,theme:"Learning",direction:"Show notes",search_terms:"book",match_terms:["book","learning"],excerpt:"Read a book."}]})};
    if(url.includes("/output")&&selectedResponse.mode==="silence") return {ok:true,json:async()=>({duration_ms:5000,cuts:[{id:1,start_ms:1000,end_ms:2000,kind:"silence",label:"Quiet audio"},{id:2,start_ms:3000,end_ms:3400,kind:"filler",label:"Euh"}]})};
    if(url.includes("/output")&&selectedResponse.mode==="clips") return {ok:true,json:async()=>({duration_ms:120000,candidates:[{id:1,start_ms:10000,end_ms:35000,score:85,excerpt:"Why? A useful example.",reasons:["clear ending boundary"]}]})};
    if(url.includes("/output")) return {ok:true,text:async()=>"1\n00:00:00,000 --> 00:00:01,000\nمرحبا"};
    throw Error("Unexpected request "+url);
  };
  class FakeXHR {
    constructor(){this.upload={};this.headers={};this.status=201;}
    open(method,url){assert.equal(method,"POST");assert.equal(url,"/api/upload");}
    setRequestHeader(key,value){this.headers[key]=value;}
    send(file){
      assert.equal(this.headers["X-Studio-Token"],"test-token");
      this.responseText=JSON.stringify({id:"source",name:file.name,size:file.size});
      this.onload();
    }
  }
  const context = vm.createContext({document:doc, fetch:fakeFetch, XMLHttpRequest:FakeXHR,
    URL:{createObjectURL:()=>"blob:local-video",revokeObjectURL(){}},encodeURIComponent,
    clearTimeout(){},setTimeout(){throw Error("unexpected polling")},console});
  vm.runInContext(script, context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(elements.engineText.textContent,"FFmpeg ready");
  assert.equal(elements.run.disabled,true);
  vm.runInContext('upload({name:"clip.mp4",size:1024})',context);
  assert.equal(elements.run.disabled,false);
  framingButtons[1].click();
  await elements.run.click();
  assert.equal(elements.activityState.textContent,"Completed");
  assert.equal(elements.outputTab.disabled,false);
  assert.match(elements.download.href,/\/api\/jobs\/a{32}\/output/);
  assert.equal(JSON.parse(requests.find(r=>r[0]==="/api/jobs")[1].body).settings.framing,"pad");
  modeButtons[1].click();
  assert.equal(elements.smartGroup.hidden,false);
  assert.equal(elements.framingGroup.hidden,true);
  selectedResponse={...selectedResponse,mode:"smart",name:"clip-smart.mp4"};
  await elements.run.click();
  const smartBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(smartBody.mode,"smart");assert.equal(smartBody.settings.detect_fps,5);
  modeButtons[2].click();
  assert.equal(elements.subtitleGroup.hidden,false);
  assert.equal(elements.resolutionGroup.hidden,true);
  selectedResponse={...selectedResponse,mode:"subtitles",name:"clip-captions.srt"};
  await elements.run.click();
  await new Promise(resolve=>setImmediate(resolve));
  const subtitleBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(subtitleBody.mode,"subtitles");assert.equal(subtitleBody.settings.language,"ar");
  assert.match(elements.captionView.textContent,/مرحبا/);
  modeButtons[3].click();
  assert.equal(elements.burnGroup.hidden,false);
  assert.equal(elements.run.disabled,true);
  elements.useLastCaption.click();
  assert.equal(elements.run.disabled,false);
  selectedResponse={...selectedResponse,mode:"burn",name:"clip-captioned.mp4"};
  await elements.run.click();
  let burnBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(burnBody.mode,"burn");assert.equal(burnBody.settings.style,"pop");
  assert.equal(burnBody.caption_job_id,"a".repeat(32));
  await vm.runInContext('uploadCaption({name:"captions.srt",size:1024})',context);
  await elements.run.click();
  burnBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(burnBody.caption_id,"imported-caption");
  assert.equal(elements.captionName.textContent,"captions.srt");
  modeButtons[4].click();
  assert.equal(elements.clipsGroup.hidden,false);
  assert.equal(elements.run.disabled,false);
  selectedResponse={...selectedResponse,id:"b".repeat(32),mode:"clips",name:"clip-plan.json"};
  await elements.run.click();
  const analysisBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(analysisBody.mode,"clips");assert.equal(analysisBody.caption_id,"imported-caption");
  assert.equal(elements.clipPanel.hidden,false);
  assert.equal(elements.clipRows.children.length,1);
  vm.runInContext('clipRows[0].start.value="12"; clipRows[0].end.value="34"',context);
  selectedResponse={...selectedResponse,id:"c".repeat(32),mode:"clip_export",name:"clips.zip"};
  await elements.exportClips.click();
  const exportBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(exportBody.mode,"clip_export");assert.equal(exportBody.plan_job_id,"b".repeat(32));
  assert.deepEqual(exportBody.selection,[{start_ms:12000,end_ms:34000}]);
  assert.equal(elements.download.download,"clips.zip");
  assert.equal(elements.outputTab.disabled,true);
  modeButtons[5].click();
  assert.equal(elements.productionGroup.hidden,false);
  assert.equal(elements.burnGroup.hidden,false);
  assert.equal(elements.burnCaptionFileGroup.hidden,true);
  assert.equal(elements.clipsGroup.hidden,false);
  assert.equal(elements.clipPanel.hidden,true);
  assert.equal(elements.run.disabled,false);
  selectedResponse={...selectedResponse,id:"d".repeat(32),mode:"production",name:"production.zip"};
  await elements.run.click();
  let productionBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(productionBody.mode,"production");
  assert.equal(productionBody.caption_id,"imported-caption");
  assert.equal(productionBody.settings.framing,"auto");
  assert.equal(productionBody.settings.style,"pop");
  assert.equal(elements.download.download,"production.zip");
  assert.equal(elements.outputTab.disabled,true);
  elements.clipSourceType.value="auto";elements.clipSourceType.events.change();
  await elements.run.click();
  productionBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(productionBody.caption_id,undefined);
  assert.equal(productionBody.settings.language,"ar");
  vm.runInContext("capabilities.smart=false",context);
  elements.productionFraming.value="smart";elements.productionFraming.events.change();
  assert.equal(elements.run.disabled,true);
  elements.productionFraming.value="auto";elements.productionFraming.events.change();
  assert.equal(elements.run.disabled,false);
  assert.match(elements.productionFramingHint.textContent,/center crop/);
  elements.productionRemoveSilence.checked=true;elements.productionRemoveSilence.events.change();
  assert.equal(elements.silenceGroup.hidden,false);
  await elements.run.click();
  productionBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(productionBody.settings.remove_silence,true);
  assert.equal(productionBody.settings.silence_minimum,.8);
  modeButtons[6].click();
  assert.equal(elements.silenceGroup.hidden,false);
  assert.equal(elements.productionGroup.hidden,true);
  elements.silenceSrt.checked=true;elements.silenceSrt.events.change();
  selectedResponse={...selectedResponse,id:"e".repeat(32),mode:"silence",name:"pause-plan.json"};
  await elements.run.click();
  const silenceBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(silenceBody.mode,"silence");
  assert.equal(silenceBody.caption_id,"imported-caption");
  assert.equal(elements.silencePanel.hidden,false);
  assert.equal(elements.silenceRows.children.length,2);
  assert.equal(vm.runInContext("silenceRows[0].check.checked",context),true);
  assert.equal(vm.runInContext("silenceRows[1].check.checked",context),false);
  assert.match(elements.silenceSummary.textContent,/1.00s shorter/);
  selectedResponse={...selectedResponse,id:"f".repeat(32),mode:"silence_export",name:"clean.mp4"};
  await elements.exportSilence.click();
  const removalBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(removalBody.mode,"silence_export");
  assert.deepEqual(removalBody.selection,[1]);
  assert.equal(elements.outputTab.disabled,false);
  assert.equal(elements.download.download,"clean.mp4");
  modeButtons[7].click();
  assert.equal(elements.brollGroup.hidden,false);
  assert.equal(elements.silencePanel.hidden,true);
  selectedResponse={...selectedResponse,id:"1".repeat(32),mode:"broll",name:"broll-plan.json"};
  await elements.run.click();
  const planBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(planBody.mode,"broll");
  assert.equal(planBody.caption_id,"imported-caption");
  assert.equal(planBody.settings.seconds,3);
  assert.equal(elements.brollPanel.hidden,false);
  assert.equal(elements.exportBroll.disabled,true);
  await vm.runInContext('uploadBroll([{name:"learning-book.png",size:1024}])',context);
  assert.match(elements.brollLibrary.textContent,/1 local asset/);
  assert.equal(vm.runInContext("suggestedAsset(brollPlan.candidates[0]).id",context),"asset-book");
  assert.equal(elements.exportBroll.disabled,true);
  vm.runInContext('brollRows[0].select.value="asset-book";updateBrollSummary()',context);
  assert.equal(elements.exportBroll.disabled,false);
  selectedResponse={...selectedResponse,id:"2".repeat(32),mode:"broll_export",name:"broll.mp4"};
  await elements.exportBroll.click();
  const brollBody=JSON.parse(requests.filter(r=>r[0]==="/api/jobs").at(-1)[1].body);
  assert.equal(brollBody.mode,"broll_export");
  assert.deepEqual(brollBody.selection,[{id:1,asset_id:"asset-book"}]);
  assert.equal(elements.outputTab.disabled,false);
  assert.equal(elements.download.download,"broll.mp4");
  elements.brollSourceType.value="auto";elements.brollSourceType.events.change();
  assert.equal(elements.subtitleGroup.hidden,false);
  vm.runInContext("capabilities.subtitles=false",context);elements.brollSourceType.events.change();
  assert.equal(elements.run.disabled,true);
});
