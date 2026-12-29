{
  const $ = (id) => document.getElementById(id);

  for (const box of document.querySelectorAll(".compare")) {
    box.querySelector("input").addEventListener("input", (e) => box.style.setProperty("--x", e.target.value + "%"));
  }

  // The ops an agent ran on the photo; each picture is the export after that step.
  const steps = [
    ["Open the photo", "A sandstone tower in the desert, with a pink reflection in the sky.",
      "imago create poster.imago --image IMG_4597.jpg"],
    ["Bring out the stone", "The same photo with lighter shadows and more detail in the rock.",
      '{"op": "develop", "settings": {"exposure": 0.15,\n "shadows": 20, "clarity": 15, "texture": 15,\n "vibrance": 10, "noise_reduction": 40}}'],
    ["Paint out a window reflection", "The pink reflection in the sky is gone.",
      '{"op": "select_shape", "shape": "ellipse",\n "x": 4720, "y": 600, "width": 330,\n "height": 260, "feather": 12}\n{"op": "heal"}\n{"op": "deselect"}'],
    ["Crop to a poster", "The photo cropped to an upright frame around the tower.",
      '{"op": "crop", "x": 2300, "y": 0,\n "width": 2771, "height": 3464}'],
    ["Find the rock", "The tower is selected, and everything else is tinted red.",
      '{"op": "select_subject"}'],
    ["Lift it onto its own layer", "The picture looks the same, but the tower is now a layer of its own.",
      '{"op": "duplicate", "layer": "L1", "name": "rock"}\n{"op": "reorder", "layer": "rock", "to": "top"}\n{"op": "mask", "layer": "rock"}\n{"op": "deselect"}'],
    ["Set the title behind it", "The word Arizona in large white capitals, partly hidden behind the top of the tower.",
      '{"op": "add_text", "name": "title",\n "text": "ARIZONA", "x": 1385, "y": 500,\n "anchor": "top", "size": 530,\n "color": "#ffffff", "font": "Cinzel-SemiBold.ttf"}\n{"op": "reorder", "layer": "title", "below": "rock"}'],
    ["Add a motto: sun and stone", "The finished poster, with the Latin line Sol et saxum above the word Arizona.",
      '{"op": "add_text", "name": "motto",\n "text": "SOL ET SAXVM", "x": 1385, "y": 290,\n "anchor": "top", "size": 120,\n "color": "#ffffff", "font": "Cinzel-SemiBold.ttf"}'],
  ];
  // Each page loads this file, so skip what is not on it.
  if ($("list")) {
    const items = steps.map(([title, alt, op], i) => {
      const li = document.createElement("li");
      const button = document.createElement("button");
      const pre = document.createElement("pre");
      button.type = "button";
      button.textContent = title;
      pre.id = "op-" + i;
      pre.textContent = op;
      button.setAttribute("aria-controls", pre.id);
      button.addEventListener("click", () => show(i));
      li.append(button, pre);
      $("list").append(li);
      new Image().src = `img/step-${i}.webp`;
      return { button, pre, alt };
    });
    const show = (n) => {
      items.forEach(({ button, pre }, i) => {
        button.setAttribute("aria-expanded", i === n);
        pre.hidden = i !== n;
      });
      $("shot").src = `img/step-${n}.webp`;
      $("shot").alt = items[n].alt;
    };
    show(steps.length - 1);
  }

  const looks = [
    ["0", "Before", "no settings"],
    ["bw", "Black and white", "black_white, contrast 35, clarity 30, blacks -25, highlights -25, blue luminance -70"],
    ["sky", "Crisp", "dehaze 30, vibrance 35, clarity 20, blacks -15"],
    ["gold", "Golden hour", "temperature 28, tint 6, exposure -0.15, gold highlights, violet shadows"],
    ["dusk", "Blue hour", "exposure -1.2, temperature -25, contrast 20, blue shadows, pink highlights"],
    ["fade", "Faded print", "blacks 50, contrast -30, saturation -40, highlights -30"],
  ];
  if ($("looks")) $("looks").innerHTML = looks.map(([file, name, values]) =>
    `<div><img src="img/look-${file}.webp" width="1000" height="500" loading="lazy" alt="Snowy mountains: ${name}"><p>${name}<code>${values}</code></p></div>`).join("");

  $("copy")?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("line").textContent);
      $("copy").textContent = "Copied";
    } catch {
      getSelection().selectAllChildren($("line"));
      $("copy").textContent = "Selected";
    }
    setTimeout(() => ($("copy").textContent = "Copy"), 2000);
  });
}
