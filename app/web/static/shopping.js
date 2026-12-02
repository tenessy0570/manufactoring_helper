document.addEventListener('alpine:init', () => {
  Alpine.data('shoppingApp', () => ({
    showBuyList: false,
    calculationSequence: 0,
    calculatorBatchKey: '',
    syncCalculatorBatch(batch,typeId,hub) {
      const key=[typeId,batch.units,hub].join(':');
      if(this.calculatorBatchKey===key)return;
      this.calculatorBatchKey=key;
      this.showBuyList=false;
      this.typeId=String(typeId);this.units=String(batch.units);this.hub=hub;
      this.calculate();
    },
    hub: 'jita',
    typeId: '',
    units: '1',
    result: null,
    names: {},
    error: '',
    message: '',
    busy: false,
    async requestApi(url, options = {}) {
      const response = await fetch(url, {
        credentials: 'same-origin',
        ...options,
        headers: {
          'X-Requested-With': 'XMLHttpRequest',
          ...options.headers
        }
      });
      if (response.status === 401) {
        location.assign('/login');
        throw Error('Please log in again.');
      }
      const data = await window.readApiResponse(response);
      if (!response.ok) throw new Error(response.status === 422 ? 'Enter a whole unit quantity between 1 and 1,000,000,000.' : 'Could not load data. Please retry.');
      return data;
    },
    get selected() {
      return this.result?.best;
    },
    getItemName(id) {
      return this.names[id] || 'Name unavailable';
    },
    async calculate() {
      if (!this.typeId) {
        this.error = 'Select a matching T2 blueprint.';
        return;
      }
      const sequence=++this.calculationSequence;
      this.busy = true;
      this.error = '';
      this.message = '';
      this.result = null;
      try {
        const id = this.typeId,
          units = this.units;
        const result = await this.requestApi('/api/v1/invention/shopping/' + id + '?' + new URLSearchParams({
          units,
          hub_id: this.hub
        }));
        if (sequence!==this.calculationSequence||id !== this.typeId || units !== this.units) return;
        this.result = result;
        const ids = [...new Set(result.options.flatMap(o => [o.source_blueprint_id, ...o.materials.map(m => m.type_id)]))];
        if (ids.length) {
          try {
            const params = new URLSearchParams();
            ids.forEach(id => params.append('type_ids', id));
            const data = await this.requestApi('/api/v1/catalog/names?' + params);
            if(sequence!==this.calculationSequence)return;
            this.names = {
              ...this.names,
              ...data.names
            };
            if (data.missing_type_ids.length) this.message = 'Some item names are unavailable. Retry to resolve them.';
          } catch (_) {
            if(sequence===this.calculationSequence)this.message = 'Item names are unavailable. Retry calculation to load them.';
          }
        }
      } catch (error) {
        if(sequence===this.calculationSequence)this.error = error.message;
      } finally {
        if(sequence===this.calculationSequence)this.busy = false;
      }
    },
    get buyListText() {
      return (this.selected?.materials || []).map(m => this.names[m.type_id] + '\t' + m.quantity).join('\n');
    },
    get canCopyBuyList() {
      return !!this.selected && this.selected.materials.every(m => !!this.names[m.type_id]);
    },
    async copyBuyList() {
      if (!this.canCopyBuyList) {
        this.message = 'Wait for item names before copying.';
        return;
      }
      const text = this.buyListText;
      try {
        await navigator.clipboard.writeText(text);
        this.message = 'Buy list copied. Paste it into EVE Multibuy (Ctrl+V).';
      } catch (_) {
        const area = document.createElement('textarea');
        area.value = text;
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.append(area);
        area.select();
        const copied = document.execCommand('copy');
        area.remove();
        this.message = copied ? 'Buy list copied. Paste it into EVE Multibuy (Ctrl+V).' : 'Clipboard unavailable. Select and copy the list below.';
        if (!copied) this.showBuyList = true;
      }
    },
    async prepare() {
      if (!this.typeId || this.busy) return;
      this.busy = true;
      this.error = '';
      try {
        await this.requestApi('/api/v1/invention/' + this.typeId + '/prepare', {
          method: 'POST'
        });
        this.message = 'Preparation requested using the shared invention cache. Select Check status shortly. No separate skill cache is created.';
      } catch (error) {
        this.error = error.message;
      } finally {
        this.busy = false;
      }
    },
  }));
});
