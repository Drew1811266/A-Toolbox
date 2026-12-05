# Choosing external technology

Use these criteria when selecting or replacing a framework, library, executable, inference runtime or model. Choose the strongest currently supported option for the specific task A-Toolbox promises. Make the decision reproducible so that a future contributor can challenge it with better evidence.

## Compare the field at decision time

Start with the user-visible result and deployment constraints. Identify the existing implementation or simplest viable baseline, the latest stable upstream release of each serious contender, and any emerging implementation with a credible advantage. Check official release notes, model cards and artifact histories when the decision is made. Record the date and the exact versions or model revisions compared. Distinguish a model release from a later edit to its card or a third-party conversion.

## Weigh three kinds of evidence

| Question | Evidence that answers it |
| --- | --- |
| What has improved? | A documented change in output quality, supported inputs, interoperability, latency, memory use, maintenance or cost that matters to the proposed tool. Identify who measured the gain and under which conditions. |
| What has the community validated? | Look for a maintained downstream integration or a deployment by another team, and for independent, reproducible comparisons on relevant tasks. Name the version, dataset, hardware and scope when reported. An integration establishes adoption. A benchmark or field report can establish measured behavior. Stars and download counts help discover candidates but carry little evidence about correctness. |
| How does it perform here? | Compare the exact candidates on the same representative files, settings and supported hardware. Check the output contract and failure cases. For model-backed tools, record task quality by input type or language, cold-start and repeat-call latency, peak memory and total installed size. Verify offline operation and the terms for the software, weights and companion assets we intend to ship. |

Prefer a newer option when its advantage matters on our workload, its quality holds up locally and there is credible independent validation. An established baseline can earn the default when it performs better under the user's constraints. A promising release with limited external evidence belongs on the evaluation list, with the specific evidence that would justify promotion.

## Record the decision and revisit it

Keep a dated note in the relevant evaluation with the alternatives, sources, fixture results, trade-off, selected revision and what would change the decision. Pin the qualified version, including a digest for model files, so a published release can be reproduced and a regression can be rolled back.

At release planning, look for credible successors and changes in upstream support. Reopen the comparison when a challenger, independent result, regression or change in licensing could affect the user's outcome. Refresh the evidence before choosing a default or shipping a material upgrade. For a compatible patch update, the release notes and relevant regression tests can be enough.

The initial media comparison shows why the exact build matters. One locally available FFmpeg build lacked the filters and codecs required for the planned exports. [Engine evaluation](evaluation/engine-fit.md)
