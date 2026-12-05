document.addEventListener('alpine:init',()=>{
 Alpine.data('localSupplyApp',()=>({
  systemName:'',systems:[],reports:[],report:null,busy:false,activityBusy:false,error:'',activityError:'',progress:'',scanErrors:[],scanCount:3,minPilots:2,minDays:1,profitableOnly:true,
  advancedOpen:false,capacity:'',budget:'',absentOnly:false,cargo:null,planning:false,cargoError:'',cargoMessage:'',showCargoText:false,
  settings:{fw_faction:'amarr',source_hub:'amarr',scenario_markup_pct:'20',sales_tax_pct:'0',haul_per_unit:'0',trial_units:'5'},
  init(){try{this.systemName=localStorage.getItem('eve.fw-supply.system')||'';Object.assign(this.settings,JSON.parse(localStorage.getItem('eve.fw-supply.settings')||'{}'));this.capacity=localStorage.getItem('eve.fw-supply.capacity')||'';this.budget=localStorage.getItem('eve.fw-supply.budget')||'';}catch(_){}this.$watch('capacity',()=>{this.cargo=null;try{localStorage.setItem('eve.fw-supply.capacity',this.capacity);}catch(_){}});this.$watch('budget',()=>{this.cargo=null;try{localStorage.setItem('eve.fw-supply.budget',this.budget);}catch(_){}});this.$watch('absentOnly',()=>this.cargo=null);this.$watch('minPilots',()=>this.cargo=null);this.$watch('minDays',()=>this.cargo=null);this.$watch('reports',()=>this.cargo=null);this.$watch('settings.fw_faction',()=>{this.systems=[];this.reports=[];this.cargo=null;this.systemName='';this.settings.source_hub={amarr:'amarr',caldari:'jita',minmatar:'hek',gallente:'dodixie'}[this.settings.fw_faction];});this.$watch('settings',()=>{this.cargo=null;try{localStorage.setItem('eve.fw-supply.settings',JSON.stringify(this.settings));}catch(_){}});},
  money(value){return value==null?'Unavailable':Number(value).toLocaleString('en-US',{maximumFractionDigits:2});},
  visibleItems(report){return report.items.filter(item=>item.pilots>=Number(this.minPilots)&&item.days>=Number(this.minDays)&&(!this.absentOnly||item.market_absent)&&(!this.profitableOnly||(item.profit_per_unit!=null&&Number(item.profit_per_unit)>0)));},
  async request(path,options={}){
   const response=await fetch('/api/v1/local-supply/'+path,{credentials:'same-origin',...options,headers:{'X-Requested-With':'XMLHttpRequest','Content-Type':'application/json',...options.headers}});
   if(response.status===401){location.assign('/login');throw Error('Please log in again.');}
   const data=await window.readApiResponse(response);
   if(!response.ok)throw Error((response.status===400||response.status===422)?'Check limits and selected FW systems.':'External data could not be loaded. Please retry later.');
   return data;
  },
  async loadSystems(){
   if(this.activityBusy)return;this.activityBusy=true;this.activityError='';
   try{this.systems=await this.request('systems?'+new URLSearchParams({faction:this.settings.fw_faction}));}catch(error){this.activityError=error.message;}finally{this.activityBusy=false;}
  },
  async getReport(name){return this.request('report?'+new URLSearchParams({...this.settings,system_name:name.trim()}));},
  async analyze(){
   if(this.busy||this.planning||!this.systemName.trim())return;
   this.busy=true;this.error='';this.cargo=null;this.reports=[];this.report=null;this.scanErrors=[];this.progress='Analyzing '+this.systemName;
   try{this.report=await this.getReport(this.systemName);this.reports=[this.report];this.report.includeCargo=this.report.system.station_ids.length>0;try{localStorage.setItem('eve.fw-supply.system',this.systemName.trim());}catch(_){}}
   catch(error){this.error=error.message;}finally{this.busy=false;this.progress='';}
  },
  async buildCargo(){
   if(this.busy||this.planning)return;
   const reports=this.reports.filter(report=>report.includeCargo);
   if(!reports.length){this.cargoError='Scan at least one system with NPC stations first.';return;}
   this.planning=true;this.cargo=null;this.cargoError='';this.cargoMessage='';this.showCargoText=false;
   try{
    this.cargo=await this.request('cargo',{method:'POST',body:JSON.stringify({...this.settings,systems:reports.map(report=>report.system.name),capacity_m3:this.capacity,budget:this.budget,min_pilots:Number(this.minPilots),min_days:Number(this.minDays),absent_only:this.absentOnly})});
   }catch(error){this.cargoError=error.message;}finally{this.planning=false;}
  },
  async copyCargo(){
   try{await navigator.clipboard.writeText(this.cargo.buy_list);this.cargoMessage='Buy list copied. Paste into EVE Multibuy (Ctrl+V).';}catch(_){this.showCargoText=true;this.cargoMessage='Select and copy the buy list below.';}
  },
  async scanWarzone(){
   if(this.busy||this.planning||this.activityBusy)return;
   this.busy=true;this.error='';this.cargo=null;this.reports=[];this.scanErrors=[];
   try{
    await this.loadSystems();if(this.activityError)throw Error(this.activityError);
    const targets=this.systems.slice(0,Math.max(1,Math.min(5,Number(this.scanCount)||3)));
    for(let i=0;i<targets.length;i++){
     this.progress='Scanning '+(i+1)+' / '+targets.length+': '+targets[i].name;
     try{this.report=await this.getReport(targets[i].name);this.report.includeCargo=this.report.system.station_ids.length>0;this.reports.push(this.report);}catch(_){this.scanErrors.push(targets[i].name);}
    }
    if(!targets.length)this.error='No active systems returned in the current snapshot.';
   }catch(error){this.error=error.message;}finally{this.busy=false;this.progress='';}
  }
 }));
});
