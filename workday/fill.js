// Injected only after the applicant reviews the destination and profile.
async function fillWorkday(expected, p) {
  const same = () => location.href === expected && location.protocol === "https:" &&
    !location.port && location.hostname.endsWith(".myworkdayjobs.com") && window === top;
  const visible = e => e.getClientRects().length && getComputedStyle(e).visibility === "visible";
  const all = selector => [...document.querySelectorAll(selector)].filter(visible);
  const one = items => items.length === 1 ? items[0] : null;
  const text = s => (s || "").replace(/[*:]/g,"").replace(/\s+/g," ").trim().toLowerCase();
  const names = {
    first:["legalNameSection_firstName","Given Name","First Name"],
    last:["legalNameSection_lastName","Family Name","Last Name"],
    street:["addressSection_addressLine1","Address Line 1"],
    suburb:["addressSection_city","Suburb/Locality","Suburb / Locality","City"],
    postcode:["addressSection_postalCode","Postal Code","Postcode"],
    state:["addressSection_countryRegion","State or Territory","State"],
    title:["legalNameSection_title","Salutation"],
    device:["phone-device-type","Phone Device Type"],
    code:["phone-country-code","Country Phone Code"],
    phone:["phone-number","Phone Number"],
    country:["countryDropdown","Country"]
  };
  const aliases = {
    title:["legalNameSection_salutation","legalNameSection_prefix"],
    device:["phoneDeviceType","phoneNumberSection_phoneDeviceType"],
    code:["countryPhoneCode","phoneNumberSection_countryPhoneCode","phoneCountryCode"],
    state:["addressSection_region","addressSection_state"]
  };
  const dropdown = k => ["title","device","code","state"].includes(k);
  function field(key) {
    const [id,...labels] = names[key];
    const ids = [id,...aliases[key]||[]];
    const candidates = all('input,select,button,[role="combobox"]').filter(e=>{
      if (e.matches("button") && e.type === "submit" && e.form) return false;
      if (e.matches("input") && !["text","tel","number","search"].includes(e.type)) return false;
      const linked = (e.getAttribute("aria-labelledby")||"").split(" ").map(x=>document.getElementById(x)?.textContent);
      if (e.matches("button") && !dropdown(key) && key!=="country") return false;
      const wrap = e.closest('[data-automation-id^="formField-"]');
      return ids.includes(e.dataset.automationId) || ids.includes(e.id) ||
        (dropdown(key) && wrap && ids.some(x=>wrap.dataset.automationId==="formField-"+x) &&
          e.matches('select,button[aria-haspopup],[role="combobox"]')) ||
        [e.getAttribute("aria-label"), ...linked, ...[...e.labels||[]].map(l=>l.innerText)].some(
          s=>labels.some(label=>text(label) === text(s)));
    });
    const exact = candidates.filter(e=>ids.includes(e.dataset.automationId) || ids.includes(e.id));
    return one(exact.length ? exact : candidates);
  }
  const value = e => e?.matches("select") ? e.selectedOptions[0]?.textContent :
    e?.matches("input") ? e.value : e?.innerText;
  const read = k => value(field(k)) || "";
  if (!same() || !field("first") || !field("last") || !field("phone") ||
      !/my information/i.test(document.body.innerText)) return "Open the Workday My Information step first.";
  if (text(read("country")) !== "australia") return "Select Australia under Country first, then retry.";
  const emails = [...all('input[type=email]').map(e=>e.value),
    ...(document.body.innerText.match(/[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/ig)||[])];
  if (!emails.some(v=>text(v)===text(p.email)) ||
      ["first","last"].some(k=>read(k) && text(read(k))!==text(p[k])))
    return "Account or name could not be matched. Check your Workday email and legal name.";
  const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
  const filled=[], review=[];
  function match(k,s,want) {
    if (!want) return false;
    const v=text(s);
    if(k==="code") return /^(?:australia\s*[-–]?\s*)?\(?\+61\)?(?:\s*[-–]?\s*australia)?$/.test(v);
    if(k==="title") return v.replace(/\.$/,"")===text(want).replace(/\.$/,"");
    if(k==="state" && text(want)==="new south wales") return /^(nsw|new south wales( \(nsw\))?)$/.test(v);
    if(k==="device") return /^(mobile|mobile phone|cell phone)$/.test(v);
    if(k==="phone") return v.replace(/[\s()-]/g,"").replace(/^(?:\+61|0)/,"")===want;
    return v===text(want);
  }
  const options = () => all('[role="option"],[role="listbox"] li,[data-automation-id="promptOption"],[data-automation-id="menuItem"]');
  async function choose(e,k,want) {
    if (options().length || !same()) return false;
    e.focus();
    if (!options().length && e.getAttribute("aria-expanded")!=="true") e.click();
    for(let n=0;n<22 && same();n++){
      const hits=options().filter(o=>match(k,o.innerText,want));
      const item=one(hits.filter(o=>!hits.some(child=>child!==o && o.contains(child))));
      if (item && !item.closest('a,button[type=submit],[aria-disabled=true],[disabled]') &&
          !item.closest('form button:not([type=button])')) {
        item.scrollIntoView({block:"nearest"});
        item.click();
        return true;
      }
      await wait(75);
    }
    if (same() && e.getAttribute("aria-expanded")==="true")
      e.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",code:"Escape",bubbles:true}));
    return false;
  }
  async function set(k,want) {
    const e=field(k);
    if (!same() || !e || !want) return false;
    const current = value(e)||"";
    if (match(k,current,want)) return true;
    if (!/^(?:select(?: one)?[.…]*|-|)$/i.test(current.trim()) || e.disabled || (e.readOnly && !dropdown(k))) return false;
    if (e.matches("select")) {
      const opt=one([...e.options].filter(o=>!o.disabled && match(k,o.textContent,want)));
      if (!opt) return false;
      e.value=opt.value;
      e.dispatchEvent(new Event("change",{bubbles:true}));
    } else if (dropdown(k) && e.matches('button,[role="combobox"]')) {
      if (!await choose(e,k,want)) return false;
    } else if (e.matches("input") && !current && ["first","last","street","suburb","postcode","phone"].includes(k)) {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(e,want);
      for (const type of ["input","change"]) e.dispatchEvent(new Event(type,{bubbles:true}));
    } else return false;
    for(let n=0;n<10;n++){ await wait(80); if(match(k,read(k),want)) break; }
    if (!match(k,read(k),want)) return false;
    filled.push(names[k][1]);
    return true;
  }
  const mobile = p.phone.replace(/[\s()-]/g,"").match(/^\+610?(4\d{8})$/);
  for(const k of ["first","last","street","suburb","postcode","state","title","device","code","phone"]) {
    if (!same()) return "Page changed. Check entries.";
    if (k==="title" && !p.title) continue;
    const want = k==="device" ? mobile && "Mobile" : k==="code" ? "+61" :
      k==="phone" ? mobile && match("code",read("code"),"+61") && mobile[1] : p[k];
    if (!await set(k,want)) review.push(names[k][1]);
  }
  return "Filled " + filled.length + " fields. " + (review.length?"Check manually — "+review.join(", ")+". ":"") +
    "Review all entries before continuing.";
}
