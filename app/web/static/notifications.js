document.addEventListener('alpine:init', () => Alpine.data('notificationsApp', () => ({
  text: '',
  delay: '10',
  unit: 'minutes',
  items: [],
  error: '',
  message: '',
  busy: false,
  timer: null,
  async request(path = '', method = 'GET', data) {
    const response = await fetch('/api/v1/notifications' + path, {
      method,
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest'
      },
      ...(data ? {
        body: JSON.stringify(data)
      } : {})
    });
    if (response.status === 401) {
      location.assign('/login');
      throw Error('Please log in again.');
    }
    const result = response.status === 204 ? null : await window.readApiResponse(response);
    if (!response.ok) throw Error(typeof result?.detail === 'string' ? result.detail : 'Notification request failed.');
    return result;
  },
  async init() {
    await this.load();
    this.timer = setInterval(() => this.load(), 15000);
  },
  destroy() {
    clearInterval(this.timer);
  },
  async load() {
    try {
      this.items = await this.request();
    } catch (e) {
      this.error = e.message;
    }
  },
  async create() {
    this.busy = true;
    this.error = '';
    try {
      await this.request('', 'POST', {
        text: this.text,
        delay: Number(this.delay),
        unit: this.unit
      });
      this.text = '';
      this.message = 'Notification scheduled.';
      await this.load();
    } catch (e) {
      this.error = e.message;
    } finally {
      this.busy = false;
    }
  },
  async cancel(item) {
    this.busy = true;
    this.error = '';
    try {
      await this.request('/' + item.id, 'DELETE');
      await this.load();
    } catch (e) {
      this.error = e.message;
    } finally {
      this.busy = false;
    }
  }
})));
