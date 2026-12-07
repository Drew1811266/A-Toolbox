(() => {
  const lastSample = new WeakMap();
  const decoded = new WeakMap();
  let issue = null;

  // getAnimations and querySelectorAll stop at each shadow boundary. Track
  // created roots and discover declarative open roots when the tree changes.
  const createdRoots = new WeakMap();
  const attachShadow = Element.prototype.attachShadow;
  let roots = [];
  let treeChanged = true;
  const observer = new MutationObserver(() => { treeChanged = true; });
  Element.prototype.attachShadow = function (options) {
    const root = attachShadow.call(this, options);
    createdRoots.set(this, root);
    treeChanged = true;
    return root;
  };

  function sceneRoots() {
    if (treeChanged || observer.takeRecords().length) {
      observer.disconnect();
      roots = [document];
      for (const root of roots) {
        observer.observe(root, { childList: true, subtree: true });
        for (const element of root.querySelectorAll("*")) {
          const shadow = createdRoots.get(element) ?? element.shadowRoot;
          if (shadow) roots.push(shadow);
        }
      }
      treeChanged = false;
    }
    return roots;
  }

  addEventListener("securitypolicyviolation", () => { issue = "blocked"; }, true);
  addEventListener("error", event => {
    if (event.target !== window) issue ??= "resource";
  }, true);
  document.fonts.addEventListener("loadingerror", () => { issue ??= "font"; });
  if (navigator.serviceWorker) {
    Object.defineProperty(navigator.serviceWorker, "register", { value() {
      issue = "blocked";
      throw new Error("Service workers are unavailable in an offline HTML render.");
    }});
  }

  function seek(time, rememberOnly = false) {
    for (const root of sceneRoots()) {
      for (const animation of root.getAnimations()) {
        // Chromium holds document time still between samples. Advance from
        // the player's actual position after any author seek, pause or resume.
        const elapsed = time - (lastSample.get(animation) ?? time);
        const current = animation.currentTime;
        if (!rememberOnly && elapsed && animation.playState === "running" && typeof current === "number") {
          animation.currentTime = current + elapsed * animation.playbackRate;
        }
        lastSample.set(animation, time);
      }
    }
  }

  async function ready() {
    // Layout starts any font loads associated with this frame's content.
    document.documentElement.getBoundingClientRect();
    await document.fonts.ready;
    for (const root of sceneRoots()) {
      if (root.querySelector("audio, video")) return "media";
      if (root.querySelector("iframe, frame, object, embed")) return "frame";
      if (root.querySelector("svg animate, svg animateTransform, svg animateMotion, svg set")) return "motion";
      for (const img of root.querySelectorAll("img")) {
        if (!img.hasAttribute("src") && !img.srcset && !img.currentSrc) continue;
        img.loading = "eager";
        const url = img.currentSrc || img.src;
        if (decoded.get(img) === url) continue;
        try {
          await img.decode();
          decoded.set(img, url);
        } catch {
          return issue ?? "resource";
        }
      }
    }
    return issue;
  }

  Object.defineProperty(window, "__aToolboxScene", { value: {
    ready,
    get issue() { return issue; },
    async decodeImages(urls) {
      for (const url of urls) {
        const img = new Image();
        img.src = url;
        try {
          await img.decode();
        } catch {
          return "resource";
        }
      }
      return issue;
    },
    async render(time) {
      seek(time);
      if ("renderFrame" in window) {
        if (typeof window.renderFrame !== "function") return "script";
        await window.renderFrame(time);
        // A callback can start an animation on this frame.
        seek(time, true);
      }
      return ready();
    }
  }});
})();
