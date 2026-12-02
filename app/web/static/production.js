document.addEventListener('alpine:init', () => {
  Alpine.data('productionApp', () => window.composePage({
    items: [],
    statusFilter: 'in_progress',
    get filteredProductions() {
      return this.items.filter(item => !this.statusFilter || item.status === this.statusFilter);
    },
    get visibleProductions() {
      return this.filteredProductions.slice(this.offset, this.offset + 50);
    },
    get totalBalance() {
      return this.items.reduce((total,item) => total + Number(item.totals.balance || 0), 0);
    },
    offset: 0,
    selected: null,
    creating: false,
    busy: false,
    error: '',
    message: '',
    details: {
      units: '',
      actual_units: '',
      comment: '',
      status: 'in_progress'
    },
    async init() {
      for (const field of ['selected?.id', 'entry.kind', 'estimateUnits', 'hub']) this.$watch(field, () => this.resetEstimate());
      this.$watch('stageDetails.manufacturing_runs',()=>{
        if(this.selectedStage){this.estimateUnits=String(this.getActionUnits());this.resetEstimate();}
      });
      await this.load();
      const requested = new URLSearchParams(location.search).get('production');
      if(requested) await this.open({id: requested});
    },
    formatMoney(value) {
      return value === null || value === undefined ? 'Not recorded' : Number(value).toLocaleString('en-US', {
        maximumFractionDigits: 2
      });
    },
    getEntryLabel(kind) {
      return {
        invention: 'Invention',
        materials: 'Materials',
        manufacturing: 'Manufacturing',
        income: 'Income'
      } [kind];
    },
    async requestApi(path = '', method = 'GET', data) {
      const r = await fetch('/api/v1/productions' + path, {
        method,
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Requested-With': 'XMLHttpRequest'
        },
        ...(data === undefined ? {} : {
          body: JSON.stringify(data)
        })
      });
      if (r.status === 401) {
        location.assign('/login');
        throw Error('Please log in again.');
      }
      if (r.status === 204) return null;
      const body = await window.readApiResponse(r);
      if (!r.ok) throw Error(typeof body.detail === 'string' ? body.detail : 'Check the entered values. Amounts must be positive or zero with at most two decimals.');
      return body;
    },
    async action(work) {
      if (this.busy) return;
      this.busy = true;
      this.error = '';
      this.message = '';
      try {
        await work();
      } catch (e) {
        this.error = e.message;
      } finally {
        this.busy = false;
      }
    },
    async fetchProductions() {
      const rows = [];
      let page;
      do {
        page = await this.requestApi('?' + new URLSearchParams({offset: rows.length, limit: 100}));
        rows.push(...page);
      } while (page.length === 100);
      return rows;
    },
    async load(offset = 0) {
      await this.action(async () => {
        this.items = await this.fetchProductions();
        this.offset = offset;
      });
    },
    startCreate() {
      this.selected = null;
      this.creating = true;
      this.typeId = null;
      this.searchText = '';
      this.matches = [];
      this.details = {
        units: '',
        actual_units: '',
        comment: '',
        status: 'in_progress'
      };
      this.error = '';
    },
    async open(item) {
      await this.action(async () => {
        this.select(await this.requestApi('/' + item.id));
      });
    },
    select(item) {
      this.selected = item;
      this.lastSourceChange = null;
      this.creating = false;
      const settings=item.estimate_settings||{hub_id:'jita',material_order_type:'sell',buy_broker_fee:0,facility_tax:0,system_cost_index:0};
      this.hub=settings.hub_id;this.side=settings.material_order_type;
      this.buyBroker=String(Number(settings.buy_broker_fee));
      this.facilityTax=String(Number(settings.facility_tax));
      this.systemIndex=String(Number(settings.system_cost_index));
      this.details = {
        units: item.units ?? '',
        actual_units: item.actual_units ?? '',
        comment: item.comment,
        status: item.status
      };
      this.estimateUnits = item.units ?? '';
      this.estimateRuns = '';
      this.purchaseRuns = '';
      this.purchaseText = '';
      this.purchaseNote = '';
      this.resetEntry();
      this.selectedStageId = '';
      if(item.stages?.length) this.selectStage(item.stages.find(stage => !stage.parent_id).id);
    },
    buildDetailsPayload() {
      return {
        ...this.details,
        units: this.details.units === '' ? null : Number(this.details.units),
        actual_units: this.details.actual_units === '' ? null : Number(this.details.actual_units)
      };
    },
    async create() {
      if (!this.typeId) {
        this.error = 'Choose a product from the suggestions.';
        return;
      }
      await this.action(async () => {
        const item = await this.requestApi('', 'POST', {
          ...this.buildDetailsPayload(),
          type_id: this.typeId
        });
        this.select(item);
        this.items = [item, ...this.items];
        this.offset = 0;
        this.message = 'Production created. Add expenses whenever you are ready.';
        try {
          this.items = await this.fetchProductions();
        } catch (_) {
          this.message = 'Production created. Refresh the history list to load the remaining batches.';
        }
      });
    },
    replace(item) {
      this.selected = item;
      this.items = this.items.map(row => row.id === item.id ? item : row);
    },
    async saveDetails() {
      await this.action(async () => {
        this.replace(await this.requestApi('/' + this.selected.id, 'PUT', this.buildDetailsPayload()));
        this.message = 'Production updated. Existing expenses are unchanged.';
      });
    },
    async removeProduction() {
      if (!confirm('Delete production: ' + this.selected.name + '? All recorded expenses and income will be permanently deleted.')) return;
      await this.action(async () => {
        const id = this.selected.id;
        await this.requestApi('/' + id, 'DELETE');
        this.items = this.items.filter(item => item.id !== id);
        this.selected = null;
        this.message = 'Production deleted.';
      });
    },
  }, [window.createProductionBlueprint, window.createProductionEstimates, window.createProductionEntries, window.createProductionPurchases, window.createProductionChain]));
});
