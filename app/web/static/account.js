document.addEventListener('alpine:init', () => Alpine.data('accountApp', () => ({
  telegramToken: '',
  telegramChatId: '',
  telegramSaved: false,
  productionDefaults: {buy_broker_fee:'0',facility_tax:'0',system_cost_index:'0'},
  productionDefaultsLoaded: false,
  inventionSkills: {},
  inventionSkillsLoaded: false,
  activeSkillGroup: 'Physics',
  mode: document.body.dataset.mode,
  user: null,
  users: [],
  error: '',
  message: '',
  busy: false,
  username: '',
  password: '',
  currentPassword: '',
  newPassword: '',
  newUsername: '',
  initialPassword: '',
  superuser: false,
  editing: null,
  resetPassword: '',
  async requestApi(path, options = {}) {
    const response = await fetch('/api/v1/accounts' + path, {
      credentials: 'same-origin',
      ...options,
      headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        ...options.headers
      }
    });
    if (response.status === 401 && this.mode !== 'login') {
      location.assign('/login');
      throw Error('Session expired');
    }
    const data = response.status === 204 ? null : await window.readApiResponse(response);
    if (!response.ok) throw Error(typeof data?.detail === 'string' ? data.detail : path==='/production-defaults'?'Rates must be numbers from 0 to 100, with at most six decimal places.':'Check the username and password (minimum 12 characters for a new password).');
    return data;
  },
  async init() {
    if (this.mode === 'login') return;
    for (const control of document.querySelectorAll('[data-invention-skill]')) this.inventionSkills[control.dataset.inventionSkill]=3;
    try {
      this.user = await this.requestApi('/me');
      if (this.mode === 'admin') await this.loadUsers();
      if (this.mode === 'skills') await this.loadInventionSkills();
      if (this.mode === 'account') {
        await this.loadProductionDefaults();
        const r = await fetch('/api/v1/notifications/settings', {
          credentials: 'same-origin'
        });
        if (r.ok) {
          const data = await window.readApiResponse(r);
          this.telegramChatId = data.chat_id || '';
          this.telegramSaved = data.token_saved;
        }
      }
    } catch (e) {
      this.error = e.message;
    }
  },
  async loadProductionDefaults() {
    try {
      const data=await this.requestApi('/production-defaults');
      this.productionDefaults=Object.fromEntries(Object.entries(data).map(([key,value])=>[key,String(Number(value))]));
      this.productionDefaultsLoaded=true;
    } catch(error) { this.error=error.message; }
  },
  async loadInventionSkills() {
    try {
      const data=await this.requestApi('/invention-skills');
      if(!data?.levels||typeof data.levels!=='object'||Array.isArray(data.levels))throw Error('Invalid skill settings');
      this.inventionSkills={...this.inventionSkills,...data.levels};
      this.inventionSkillsLoaded=true;
    } catch(error) { this.error='Could not load invention skills. Please retry.'; }
  },
  async saveInventionSkills() {
    if(this.busy||!this.inventionSkillsLoaded)return;
    this.busy=true;this.error='';this.message='';
    try {
      const levels=Object.fromEntries(Object.entries(this.inventionSkills).map(([key,value])=>[key,Number(value)]));
      const data=await this.requestApi('/invention-skills',{method:'PUT',body:JSON.stringify({levels})});
      if(!data?.levels||typeof data.levels!=='object'||Array.isArray(data.levels))throw Error('Invalid skill settings');
      this.inventionSkills={...this.inventionSkills,...data.levels};
      this.message='Invention skills saved. Recalculate to apply them; recorded expenses stay unchanged.';
    } catch(error) {this.error='Could not save invention skills. Choose a level from I to V for each skill.';}
    finally {this.busy=false;}
  },
  async saveProductionDefaults() {
    if(this.busy||!this.productionDefaultsLoaded)return;
    this.busy=true;this.error='';this.message='';
    try {
      const data=await this.requestApi('/production-defaults',{method:'PUT',body:JSON.stringify(this.productionDefaults)});
      this.productionDefaults=Object.fromEntries(Object.entries(data).map(([key,value])=>[key,String(Number(value))]));
      this.message='Production defaults saved. New productions will use these rates.';
    } catch(error) {this.error=error.message;}
    finally {this.busy=false;}
  },
  async saveTelegram() {
    this.error = '';
    this.message = '';
    this.busy = true;
    try {
      const response = await fetch('/api/v1/notifications/settings', {
        method: 'PUT',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Requested-With': 'XMLHttpRequest'
        },
        body: JSON.stringify({
          chat_id: this.telegramChatId,
          bot_token: this.telegramToken || null
        })
      });
      const data = await window.readApiResponse(response);
      if (!response.ok) throw Error(typeof data?.detail === 'string' ? data.detail : 'Check your Telegram settings.');
      this.telegramSaved = data.token_saved;
      this.message = 'Telegram settings saved.';
    } catch (e) {
      this.error = e.message;
    } finally {
      this.telegramToken = '';
      this.busy = false;
    }
  },
  async submitLogin() {
    this.error = '';
    this.busy = true;
    try {
      await this.requestApi('/login', {
        method: 'POST',
        body: JSON.stringify({
          username: this.username,
          password: this.password
        })
      });
      this.password = '';
      const target = new URL(new URLSearchParams(location.search).get('next') || '/', location.origin);
      location.assign(target.origin === location.origin ? target.pathname + target.search : '/');
    } catch (e) {
      this.error = e.message;
    } finally {
      this.busy = false;
    }
  },
  async logout() {
    this.error = '';
    try {
      await this.requestApi('/logout', {
        method: 'POST'
      });
      location.assign('/login');
    } catch (e) {
      this.error = e.message;
    }
  },
  async changePassword() {
    this.error = '';
    this.busy = true;
    try {
      await this.requestApi('/password', {
        method: 'POST',
        body: JSON.stringify({
          current_password: this.currentPassword,
          new_password: this.newPassword
        })
      });
      this.currentPassword = '';
      this.newPassword = '';
      location.assign('/login?changed=1');
    } catch (e) {
      this.error = e.message;
    } finally {
      this.busy = false;
    }
  },
  async loadUsers() {
    this.users = await this.requestApi('/users');
  },
  async createUser() {
    this.error = '';
    this.busy = true;
    try {
      await this.requestApi('/users', {
        method: 'POST',
        body: JSON.stringify({
          username: this.newUsername,
          password: this.initialPassword,
          is_superuser: this.superuser
        })
      });
      this.newUsername = '';
      this.initialPassword = '';
      this.superuser = false;
      this.message = 'User created.';
      await this.loadUsers();
    } catch (e) {
      this.error = e.message;
    } finally {
      this.busy = false;
    }
  },
  async toggleUser(target) {
    if (!confirm((target.is_active ? 'Disable ' : 'Enable ') + target.username + '?')) return;
    this.error = '';
    try {
      await this.requestApi('/users/' + target.id, {
        method: 'PATCH',
        body: JSON.stringify({
          is_active: !target.is_active
        })
      });
      await this.loadUsers();
    } catch (e) {
      this.error = e.message;
    }
  },
  async saveReset() {
    this.error = '';
    this.busy = true;
    try {
      await this.requestApi('/users/' + this.editing.id, {
        method: 'PATCH',
        body: JSON.stringify({
          password: this.resetPassword
        })
      });
      this.resetPassword = '';
      this.editing = null;
      this.message = 'Password reset. Existing sessions revoked.';
    } catch (e) {
      this.error = e.message;
    } finally {
      this.busy = false;
    }
  },
})));
