/* Vergaderzaal: speelt de clips naadloos achter elkaar af.
   Twee video's op elkaar: de volgende clip staat al geladen klaar, zodat het beeld nooit even wegvalt. */
function NocturoZaal(box, clips) {
  if (!box || !clips || !clips.length) return;
  function maak() {
    var v = document.createElement('video');
    v.muted = true; v.playsInline = true; v.setAttribute('playsinline', ''); v.setAttribute('muted', '');
    v.preload = 'auto';
    v.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block';
    box.appendChild(v); return v;
  }
  var i = 0;
  try { i = (parseInt(sessionStorage.getItem('zaal_i') || '0', 10) || 0) % clips.length; } catch (e) {}
  function url(n) { var c = clips[n % clips.length]; return c.charAt(0) === '/' ? c : '/media/' + c; }
  var nu = maak();
  if (clips.length === 1) { nu.loop = true; nu.src = url(0); nu.play().catch(function () {}); return; }
  var klaar = maak();
  nu.style.zIndex = 2; klaar.style.zIndex = 1;
  nu.src = url(i); nu.play().catch(function () {});
  klaar.src = url(i + 1); klaar.load();
  function wissel() {
    i = (i + 1) % clips.length;
    try { sessionStorage.setItem('zaal_i', i); } catch (e) {}
    var oud = nu; nu = klaar; klaar = oud;
    nu.currentTime = 0;
    nu.play().catch(function () {});
    nu.style.zIndex = 2; klaar.style.zIndex = 1;   // de vorige blijft eronder op zijn laatste beeld staan
    setTimeout(function () { klaar.src = url(i + 1); klaar.load(); }, 300);
  }
  [nu, klaar].forEach(function (v) { v.addEventListener('ended', function () { if (v === nu) wissel(); }); });
}
