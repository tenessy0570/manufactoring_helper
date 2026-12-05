async function checkLocalSupply(){
 const a=Alpine.$data(document.body),original=window.fetch;let savedReports=[],savedCargo=null;
 window.fetch=async url=>new Response(JSON.stringify(String(url).includes('/systems')?[{system_id:1,name:'Auga',ship_kills:500,faction:'Amarr'}]:{system:{system_id:1,name:'Auga',security:.7,station_ids:[3],station_names:{3:'Station'}},checked_at:new Date().toISOString(),references:2,inspected:1,failed_killmails:1,warnings:['Partial sample'],items:[{type_id:2048,name:'Damage Control II',losses:1,destroyed:2,dropped:1,pilots:3,days:2,local_stock:null,local_price:null,source_price:100,source_stale:false,profit_per_unit:20,trial_profit:100,trial_investment:500,sale_price:120,price_basis:'scenario',markup_pct:null,market_complete:false}]}));
 try{
  const factionSelect=document.querySelector('[x-model="settings.fw_faction"]');
  if(!factionSelect||factionSelect.options.length!==4)throw Error('Four FW factions missing');
  await a.loadSystems();if(a.systems[0].name!=='Auga')throw Error('Activity results missing');
  a.systemName='Auga';await a.analyze();await a.$nextTick();
  if(a.report.inspected!==1||a.busy||a.error)throw Error('Supply report failed');
  if(!document.querySelector('.supply-report').textContent.includes('Partial / unavailable'))throw Error('Missing market coverage warning');
  if(!document.querySelector('.supply-report img[src*="/2048/icon"]'))throw Error('Missing item icon');
  await a.scanWarzone();await a.$nextTick();
  if(a.reports.length!==1||a.busy||a.scanErrors.length)throw Error('FW scan did not finish');
  if(document.querySelector('[x-model="report.deliveryStation"]'))throw Error('Manual station selection remains');
  if(document.querySelector('.supply-report').open)throw Error('System details should be collapsed');
  a.capacity='100';a.budget='1000';await a.$nextTick();
  let body=null;
  window.fetch=async(url,options)=>{body=JSON.parse(options.body);return new Response(JSON.stringify({source_hub:'amarr',capacity_m3:'100',budget:'1000',used_m3:'3',investment:'300',profit:'60',optimal:true,lines:[{type_id:2048,name:'Damage Control II',system_id:1,system_name:'Auga',station_name:'Station',quantity:3,volume_m3:'3',investment:'300',profit:'60',price_basis:'scenario'}],warnings:[],buy_list:'Damage Control II\t3'}));};
  await a.buildCargo();await a.$nextTick();
  if(!a.cargo||body.capacity_m3!=='100'||'destinations' in body||body.fw_faction!=='amarr'||'items' in body)throw Error('Cargo limits or server-side refresh input incorrect');
  if(!document.querySelector('.supply-cargo-result table'))throw Error('Cargo allocation table missing');
  savedReports=structuredClone(Alpine.raw(a.reports));savedCargo=structuredClone(Alpine.raw(a.cargo));
  a.absentOnly=true;await a.$nextTick();
  if(a.visibleItems(a.reports[0]).length!==0||a.cargo!==null)throw Error('Partial market was treated as confirmed missing');
  a.absentOnly=false;await a.$nextTick();
  window.fetch=async()=>new Response('private failure',{status:500});await a.analyze();
  if(!a.error||a.error.includes('private')||a.busy)throw Error('Unsafe or missing error feedback');
  return 'PASS: local supply activity, loss sample, unknown stock, icons and safe errors';
 }finally{window.fetch=original;a.error='';a.reports=savedReports;await a.$nextTick();a.cargo=savedCargo;await a.$nextTick();}
}
