window.createProductionChain = () => ({
  selectedStageId: '',
  stageDetails: {manufacturing_runs: '', actual_units: '', status: 'in_progress', comment: ''},
  chainRuns: '1',
  lastSourceChange: null,
  get selectedStage() {
    return (this.selected?.stages || []).find(stage => stage.id === this.selectedStageId) || null;
  },
  isStageActive(id) {
    const stages=this.selected?.stages||[];
    let stage=stages.find(stage=>stage.id===id);
    const seen=new Set();
    while(stage?.parent_id) {
      if(seen.has(stage.id))return false;seen.add(stage.id);
      const parent=stages.find(item=>item.id===stage.parent_id);
      const input=parent?.materials.find(material=>material.supplied_by===stage.id);
      if(!parent||!input||input.buy_instead)return false;
      stage=parent;
    }
    return !!stage;
  },
  getVisibleStages() {
    return [...(this.selected?.stages||[])].reverse().filter(stage=>!stage.parent_id||this.isStageActive(stage.parent_id));
  },
  getActionRuns() {
    return Number(this.selectedStage?this.stageDetails.manufacturing_runs:this.purchaseRuns);
  },
  getActionUnits() {
    return this.selectedStage?this.getActionRuns()*this.selectedStage.units_per_run:Number(this.details.units);
  },
  get stageAllowsInvention() {return this.selectedStage?.requires_invention!==false;},
  async setStageSource(stage,source) {
    await this.action(async()=>{
      this.replace(await this.requestApi('/'+this.selected.id+'/stages/'+stage.id+'/source','PUT',{source}));
      this.lastSourceChange={stageId:stage.id,source:source==='buy'?'build':'buy'};
      this.selectStage(source==='buy'?stage.parent_id:stage.id);
      this.message=source==='buy'?'Component changed to Buy. Stage details and recorded expenses are kept.':'Component changed to Build. Previous stage settings restored.';
    });
  },
  async undoSourceChange() {
    const change=this.lastSourceChange;
    if(!change)return;
    const stage=this.selected.stages.find(stage=>stage.id===change.stageId);
    if(stage)await this.setStageSource(stage,change.source);
    if(!this.error)this.lastSourceChange=null;
  },
  async changeInputSource(material) {
    if(!material.supplied_by)return this.buildStageInput(material);
    const stage=this.selected.stages.find(stage=>stage.id===material.supplied_by);
    await this.setStageSource(stage,material.buy_instead?'build':'buy');
  },
  selectStage(id) {
    this.selectedStageId = id || '';
    const stage = this.selectedStage;
    this.stageDetails = stage ? {
      manufacturing_runs: String(stage.manufacturing_runs), actual_units: stage.actual_units ?? '',
      status: stage.status, comment: stage.comment
    } : {manufacturing_runs: '', actual_units: '', status: 'in_progress', comment: ''};
    if(stage) {
      this.purchaseRuns = '';
      this.estimateUnits = String(stage.manufacturing_runs * stage.units_per_run);
      this.hub = stage.settings.hub_id;
      this.side = stage.settings.material_order_type;
      this.buyBroker = String(Number(stage.settings.buy_broker_fee));
      this.facilityTax = String(Number(stage.settings.facility_tax));
      this.systemIndex = String(Number(stage.settings.system_cost_index));
    } else {
      this.purchaseRuns = '';
      this.estimateUnits = this.details.units ?? '';
    }
    this.purchaseText = this.purchaseNote = '';
    this.resetEntry('materials');
  },
  getStageName(id) {
    return (this.selected?.stages || []).find(stage => stage.id === id)?.name || 'Whole batch';
  },
  assignEntryStage(id) {
    const entry = {...this.entry}, editingId = this.editingId;
    this.selectStage(id);
    this.entry = entry;this.editingId = editingId;this.resetEstimate();
  },
  getStageRecordedCost(id) {
    return (this.selected?.entries || []).filter(entry => entry.stage_id === id && entry.kind !== 'income')
      .reduce((total, entry) => total + Number(entry.amount), 0);
  },
  getStageEstimate(stage) {
    const amounts = [stage.estimated_materials, stage.estimated_manufacturing, stage.estimated_invention];
    return amounts.some(value => value === null) ? null : amounts.reduce((total, value) => total + Number(value), 0);
  },
  async saveStage() {
    await this.action(async () => {
      const id = this.selectedStageId;
      const result = await this.requestApi('/'+this.selected.id+'/stages/'+id, 'PUT', {
        ...this.stageDetails, manufacturing_runs: Number(this.stageDetails.manufacturing_runs),
        actual_units: this.selectedStage.parent_id
          ? (this.stageDetails.actual_units === '' ? null : Number(this.stageDetails.actual_units))
          : this.selected.actual_units
      });
      this.replace(result);
      this.selectStage(id);
      this.message = 'Stage updated. Recorded expenses are unchanged.';
    });
  },
  async initialiseChain() {
    await this.action(async () => {
      const result = await this.requestApi('/'+this.selected.id+'/chain', 'POST', {
        manufacturing_runs: Number(this.chainRuns), hub_id: this.hub, material_order_type: this.side,
        buy_broker_fee: this.buyBroker || '0', facility_tax: this.facilityTax || '0',
        system_cost_index: this.systemIndex || '0', include_invention_cost: false
      });
      this.replace(result);this.selectStage(result.stages[0].id);
      this.message = 'Chain created. Existing transactions remain recorded once against the batch. Estimates are not expenses.';
    });
  },
  async buildStageInput(material) {
    const runs = prompt('Manufacturing runs for '+material.name+' (whole runs):', '1');
    if(runs === null)return;
    if(!Number.isInteger(Number(runs)) || Number(runs)<1 || Number(runs)>1e9) {
      this.error = 'Enter 1-1,000,000,000 manufacturing runs.';return;
    }
    await this.action(async () => {
      const result = await this.requestApi('/'+this.selected.id+'/stages','POST', {
        parent_id: this.selectedStageId, type_id: material.type_id, manufacturing_runs: Number(runs)
      });
      this.replace(result);
      const child = result.stages.find(stage => stage.parent_id === this.selectedStageId && stage.type_id === material.type_id);
      this.selectStage(child.id);
      this.message = 'Component stage added. Its output is excluded from parent purchases.';
    });
  },
});
