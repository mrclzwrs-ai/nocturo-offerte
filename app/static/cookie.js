/* Nocturo – cookiebalk + Google Analytics (G-35E1NYQ6CX)
   Google Analytics laadt pas NA "Akkoord". Wie weigert, wordt niet geteld. */
(function () {
  var GA_ID = 'G-35E1NYQ6CX';
  var SLEUTEL = 'nocturo-cookies'; // 'ja' of 'nee'

  var TXT = {
    nl: { t: 'Wij gebruiken cookies om te zien hoe onze website wordt gebruikt, zodat we hem kunnen verbeteren.', ja: 'Accepteren', nee: 'Weigeren', p: 'Meer info' },
    en: { t: 'We use cookies to see how our website is used, so we can improve it.', ja: 'Accept', nee: 'Decline', p: 'More info' },
    de: { t: 'Wir verwenden Cookies, um zu sehen, wie unsere Website genutzt wird, damit wir sie verbessern können.', ja: 'Akzeptieren', nee: 'Ablehnen', p: 'Mehr Infos' },
    fr: { t: 'Nous utilisons des cookies pour voir comment notre site est utilisé, afin de l\'améliorer.', ja: 'Accepter', nee: 'Refuser', p: 'En savoir plus' },
    es: { t: 'Usamos cookies para ver cómo se usa nuestra web y así poder mejorarla.', ja: 'Aceptar', nee: 'Rechazar', p: 'Más info' }
  };

  function taal() {
    var l = (document.documentElement.lang || '').slice(0, 2).toLowerCase();
    if (!TXT[l]) { try { l = localStorage.getItem('nocturo-taal') || ''; } catch (e) { l = ''; } }
    if (!TXT[l]) l = (navigator.language || 'en').slice(0, 2).toLowerCase();
    return TXT[l] ? l : 'en';
  }
  function lees() { try { return localStorage.getItem(SLEUTEL); } catch (e) { return null; } }
  function bewaar(w) { try { localStorage.setItem(SLEUTEL, w); } catch (e) {} }

  var geladen = false;
  function laadGA() {
    if (geladen) return; geladen = true;
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { dataLayer.push(arguments); };
    gtag('js', new Date());
    gtag('config', GA_ID);
    var s = document.createElement('script');
    s.async = true; s.src = 'https://www.googletagmanager.com/gtag/js?id=' + GA_ID;
    document.head.appendChild(s);
  }

  // Belangrijke kliks meten (alleen als GA aan staat)
  document.addEventListener('click', function (e) {
    if (!geladen || !window.gtag) return;
    var a = e.target.closest && e.target.closest('a');
    if (!a) return;
    var h = a.getAttribute('href') || '';
    var plek = (a.closest('section,header,footer,.held') || {}).id || '';
    if (h.indexOf('/aanmelden') > -1) gtag('event', 'klik_aanmelden', { plek: plek || 'pagina' });
    else if (h.indexOf('/demo') > -1) gtag('event', 'klik_demo', { plek: plek || 'pagina' });
    else if (h.indexOf('/login') > -1) gtag('event', 'klik_login');
    else if (h.indexOf('payhip.com') > -1) gtag('event', 'klik_cursus');
    else if (h.indexOf('mailto:') === 0) gtag('event', 'klik_mail');
  }, true);
  // Aanmeldformulier echt verstuurd?
  document.addEventListener('submit', function (e) {
    if (!geladen || !window.gtag) return;
    var a = (e.target && e.target.getAttribute('action')) || '';
    if (a.indexOf('/aanmelden') > -1) gtag('event', 'aanmelding_verstuurd');
    else if (a.indexOf('/login') > -1) gtag('event', 'inloggen');
  }, true);
  // Promofilm gestart?
  document.addEventListener('play', function (e) {
    if (geladen && window.gtag && e.target && e.target.tagName === 'VIDEO' && e.target.hasAttribute('controls'))
      gtag('event', 'film_gestart');
  }, true);

  var balk = null;
  function vul() {
    if (!balk) return;
    var t = TXT[taal()];
    balk.querySelector('.nc-t').textContent = t.t + ' ';
    balk.querySelector('.nc-p').textContent = t.p;
    balk.querySelector('.nc-ja').textContent = t.ja;
    balk.querySelector('.nc-nee').textContent = t.nee;
  }
  function toonBalk() {
    var css = document.createElement('style');
    css.textContent =
      '#nc-balk{position:fixed;left:12px;right:12px;bottom:12px;z-index:9999;max-width:640px;margin:0 auto;' +
      'background:#fff;color:#1F2A33;border:1px solid #E7E1D6;border-radius:14px;box-shadow:0 8px 30px rgba(0,0,0,.18);' +
      'padding:14px 16px;font:15px/1.5 Inter,system-ui,sans-serif;display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}' +
      '#nc-balk p{margin:0;flex:1 1 260px}#nc-balk a{color:#18A58C}' +
      '#nc-balk .nc-k{display:flex;gap:8px;flex:0 0 auto}' +
      '#nc-balk button{font:500 14px Inter,system-ui,sans-serif;border-radius:10px;padding:10px 16px;cursor:pointer;border:1px solid #18A58C}' +
      '#nc-balk .nc-ja{background:#18A58C;color:#fff}#nc-balk .nc-nee{background:#fff;color:#18A58C}';
    document.head.appendChild(css);
    balk = document.createElement('div');
    balk.id = 'nc-balk'; balk.setAttribute('role', 'dialog');
    balk.innerHTML = '<p><span class="nc-t"></span><a class="nc-p" href="https://nocturoapps.com/privacy.html"></a></p>' +
      '<div class="nc-k"><button class="nc-nee" type="button"></button><button class="nc-ja" type="button"></button></div>';
    document.body.appendChild(balk);
    vul();
    balk.querySelector('.nc-ja').onclick = function () { bewaar('ja'); balk.remove(); balk = null; laadGA(); };
    balk.querySelector('.nc-nee').onclick = function () { bewaar('nee'); balk.remove(); balk = null; };
    // taal van de balk meeveranderen als de bezoeker een andere taal kiest
    new MutationObserver(vul).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
  }

  // Voor de privacypagina: keuze opnieuw maken
  window.nocturoCookiesOpnieuw = function () { try { localStorage.removeItem(SLEUTEL); } catch (e) {} location.reload(); };

  function start() {
    var k = lees();
    if (k === 'ja') laadGA();
    else if (k !== 'nee') toonBalk();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
