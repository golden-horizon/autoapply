const button = document.querySelector("button");
const statusLine = document.querySelector("#result");
async function init() {
  const [tab] = await chrome.tabs.query({active:true,currentWindow:true});
  const url = new URL(tab.url);
  if (url.protocol !== "https:" || !url.hostname.endsWith(".myworkdayjobs.com") || url.port)
    throw Error();
  const p = await (await fetch("profile.json")).json();
  document.querySelector("#site").textContent = url.hostname + url.pathname;
  document.querySelector("#preview").textContent = [
    [p.title,p.first,p.last].filter(Boolean).join(" "), p.email,p.phone,p.street,
    [p.suburb,p.state,p.postcode].filter(Boolean).join(" ")
  ].join("\n");
  button.disabled = false;
  button.onclick = async () => {
    button.disabled = true;
    statusLine.textContent = "Checking fields…";
    try {
      const [{result}] = await chrome.scripting.executeScript({
        target:{tabId:tab.id},func:fillWorkday,args:[url.href,p]
      });
      statusLine.textContent = result || "Check the page manually.";
    } catch { statusLine.textContent = "Could not fill. Check the current tab."; }
    finally { button.disabled = false; }
  };
}
init().catch(()=>statusLine.textContent="Open My Information on your employer’s Workday jobs site.");
