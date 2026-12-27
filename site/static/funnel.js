// Funnel events (zero-cost, same-origin beacons counted by path in Cloudflare zone analytics).
// Privacy: the beacon never carries a Referer (no-referrer), and dataLayer entries
// record only the page path — never the query string, checkout URL or order id.
(function(){try{
 var sent={};
 function track(name,detail){
   var key=name+JSON.stringify(detail||{});
   if(sent[key])return; sent[key]=1;
   window.dataLayer=window.dataLayer||[];
   window.dataLayer.push(Object.assign({event:name},detail||{}));
   try{ if(window.fetch) fetch('/__funnel/'+encodeURIComponent(name),{method:'GET',cache:'no-store',keepalive:true,referrerPolicy:'no-referrer'}).catch(function(){}); }catch(e){}
 }
 window.ciTrack=track;
 if(location.pathname==='/pricing/')track('pricing_view',{page:location.pathname});
 document.addEventListener('click',function(e){
   var a=e.target.closest&&e.target.closest('a[href*="creem.io"]');
   if(a)track('creem_checkout_click',{target:'creem_checkout',page:location.pathname});
   var p=e.target.closest&&e.target.closest('a[href^="/pricing/"],a[href="/pricing"]');
   if(p)track('pricing_click',{page:location.pathname});
 },true);
 function checkResult(el){
   var t=el.getAttribute('data-result-type');
   if(t&&t!=='idle'&&!el.hidden)track('checker_result',{page:location.pathname});
 }
 document.querySelectorAll('[data-checker-result]').forEach(function(el){
   checkResult(el);
   new MutationObserver(function(){checkResult(el);}).observe(el,{attributes:true,attributeFilter:['data-result-type','hidden']});
 });
}catch(e){}})();
