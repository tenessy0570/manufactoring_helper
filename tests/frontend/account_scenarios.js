function prepareAccountPreview() {
  const app = Alpine.$data(document.body);
  app.user = {username: 'Demo user', is_superuser: false};
  app.error = '';
}
function checkAccountLayout() {
  const cards = [...document.querySelectorAll('.account-settings-card')];
  if (cards.length !== 2 || document.documentElement.scrollWidth > innerWidth + 1)
    throw Error('Account layout');
  for (const card of cards) {
    const bounds = card.getBoundingClientRect();
    for (const input of card.querySelectorAll('input')) {
      const rect = input.getBoundingClientRect();
      if (rect.left < bounds.left || rect.right > bounds.right)
        throw Error('Account input overflow');
    }
  }
  const first=cards[0].getBoundingClientRect(), second=cards[1].getBoundingClientRect();
  if(innerWidth>1000 && second.left<first.right) throw Error('Desktop account cards must be side by side');
  if(innerWidth<=1000 && second.top<first.bottom) throw Error('Mobile account cards must stack');
  return 'PASS: account settings cards';
}
