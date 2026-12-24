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
  function field(key) {
    const [id,...labels] = names[key];
    return one(all('input,select,button[aria-haspopup="listbox"],button[aria-haspopup="true"],button[data-automation-id]').filter(e=>{
      if (e.matches("button") && e.type === "submit" && e.form) return false;
      if (e.matches("input") && !["text","tel","number","search"].includes(e.type)) return false;
      const linked = (e.getAttribute("aria-labelledby")||"").split(" ").map(x=>document.getElementById(x)?.textContent);
      return e.dataset.automationId === id ||
        [e.getAttribute("aria-label"), ...linked, ...[...e.labels||[]].map(l=>l.innerText)].some(
          s=>labels.some(label=>text(label) === text(s)));
    }));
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
  const match = (k,s,want) => k==="code" ? /^(?:australia\s*)?\(?\+61\)?(?:\s*[-–]?\s*australia)?$/i.test(s.trim()) :
    text(s)===text(want);
  async function set(k,want) {
    const e=field(k);
    if (!same() || !e || !want) return false;
    const current = value(e)||"";
    if (match(k,current,want)) return true;
    if (!/^(?:select(?: one)?[.…]*|-|)$/i.test(current.trim()) || e.disabled || e.readOnly) return false;
    if (e.matches("select")) {
      const opt=one([...e.options].filter(o=>!o.disabled && match(k,o.textContent,want)));
      if (!opt) return false;
      e.value=opt.value;
      e.dispatchEvent(new Event("change",{bubbles:true}));
    } else if (e.matches('button[aria-haspopup="listbox"],button[aria-haspopup="true"]')) {
      if (all('[role=option]').length) return false;
      e.click();
      for(let n=0;n<12 && !all('[role=option]').length;n++) await wait(70);
      const opt=one(all('[role=option]').filter(o=>match(k,o.innerText,want)));
      if (!same() || !opt || opt.closest('a,button[type=submit]') || (opt.form && opt.type==="submit")) {
        if (same() && e.getAttribute("aria-expanded")==="true") e.click();
        return false;
      }
      opt.click();
    } else if (e.matches("input") && !current && ["first","last","street","suburb","postcode","phone"].includes(k)) {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(e,want);
      for (const type of ["input","change"]) e.dispatchEvent(new Event(type,{bubbles:true}));
    } else return false;
    await wait(130);
    if (!match(k,read(k),want)) return false;
    filled.push(names[k][1]);
    return true;
  }
  const mobile = p.phone.replace(/[\s()-]/g,"").match(/^\+610?(4\d{8})$/);
  for(const k of ["first","last","street","suburb","postcode","state","title","device","code","phone"]) {
    if (!same()) return "Page changed. Check entries.";
    if (k==="title" && !p.title) continue;
    const want = ({device:mobile && "Mobile",code:"+61",phone:mobile && match("code",read("code"),"+61") && mobile[1]})[k] ?? p[k];
    if (!await set(k,want)) review.push(names[k][1]);
  }
  return "Filled " + filled.length + " fields. " + (review.length?"Check manually — "+review.join(", ")+". ":"") +
    "Review all entries before continuing.";
}
