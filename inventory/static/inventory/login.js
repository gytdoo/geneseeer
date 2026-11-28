/* Login page with guests allowed: the button reads "Continue as guest" until something is typed. */
(() => {
  const form = document.getElementById('loginform');
  const show = () => {
    const typed = Boolean(form.username.value.trim() || form.password.value);
    document.getElementById('logintext').textContent = typed ? 'Log in' : 'Continue as guest';
    document.getElementById('askey').hidden = !typed;
    document.getElementById('asguest').hidden = typed;
  };
  form.addEventListener('input', show);
  show();
})();
