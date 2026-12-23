Network Circos Plots (``circos-plot``)
======================================

The ``drive utilities circos-plot`` subcommand generates a circos plot for a single network identified by DRIVE.

- **Outer blocks** represent individual IDs in the network, colored by case/control status.
- **Chords** represent phase-matched pairwise IBD segments between individuals in the network, filling each sector's arc without overlapping and colored by segment length in centimorgans (cM).
- Within-individual segments (e.g., ``ind.1``–``ind.2`` from inbreeding or runs of homozygosity) are preserved and rendered as internal loops on that individual's sector.
- All individuals listed in the network's ``IDs`` column are included on the outer ring even if they have zero qualifying segments.

.. figure:: /assets/images/network_7_circos.png
   :alt: Example circos plot for simulated Network 7 showing case, excluded, and control outer blocks with length-colored pairwise IBD chords.
   :align: center
   :width: 70%

   Example output for simulated Network 7 colored using ``--case-col NS_324.11_cases_in_network`` and ``--exclude-col phenoC_excluded_in_network``.

Color Encodings
---------------

Outer Individual Blocks
```````````````````````

.. list-table::
   :header-rows: 1

   * - Status
     - Color
     - Hex
   * - Case
     - Magenta
     - ``#c51b7d``
   * - Control
     - Light grey
     - ``#d3d3d3``
   * - Excluded
     - Amber
     - ``#fe9929``
   * - Unknown (no status source or missing ID)
     - Light grey
     - ``#d3d3d3``

IBD Segment Chords
``````````````````

.. list-table::
   :header-rows: 1

   * - Segment Length
     - Color
     - Hex
   * - ``[0, 3)`` cM
     - Grey
     - ``#808080``
   * - ``[3, 10)`` cM
     - Red
     - ``#d62728``
   * - ``[10, inf)`` cM
     - Blue
     - ``#1f77b4``

.. note::

   ``--min-cm`` defaults to ``3.0`` (matching ``drive cluster`` and ``drive utilities pull-segments``). To display ``[0, 3)`` cM grey chords, pass a lower value such as ``-m 0`` or ``-m 2``.

Example Commands
----------------

Color using columns in the DRIVE results file
`````````````````````````````````````````````

Use ``--case-col`` (and optionally ``--exclude-col``) to read status directly from the DRIVE results file. If ``--exclude-col`` is omitted and ``--case-col`` ends with ``_cases_in_network``, DRIVE automatically checks for the companion ``*_excluded_in_network`` column.

.. code:: bash

   drive utilities circos-plot \
     -n 7 \
     -i results.drive_networks.txt \
     --ibd raw_segments.ibd.gz \
     -t 20:4666882-4682236 \
     --case-col NS_324.11_cases_in_network \
     --exclude-col NS_324.11_excluded_in_network \
     -o network_7_circos.png

Color using an external phenotype file
``````````````````````````````````````

Use ``--phenotype-file`` to load case/control/excluded status from a tab-separated file where the first column contains unphased individual IDs (without ``.1`` or ``.2`` phase suffixes) and binary phenotype columns are encoded as ``1`` (case), ``0`` (control), and ``-1``/``NA`` (excluded).

.. code:: bash

   drive utilities circos-plot \
     -n 0 \
     -i results.drive_networks.txt \
     --ibd raw_segments.ibd.gz \
     -t 20:4666882-4682236 \
     --phenotype-file phenotypes.tsv \
     --phenotype-name traitA \
     -m 0 \
     --title "Network 0 (traitA)" \
     -o network_0_circos.svg

.. warning::

   ``--phenotype-file`` cannot be combined with ``--case-col`` or ``--exclude-col``.

Plot without case/control status
````````````````````````````````

If no status source is provided, all outer blocks default to light grey (``unknown``).

.. code:: bash

   drive utilities circos-plot \
     -n 0 \
     -i results.drive_networks.txt \
     --ibd raw_segments.ibd.gz \
     -t 20:4666882-4682236 \
     -o network_0_circos.png

Command-Line Options
--------------------

.. list-table::
   :header-rows: 1

   * - Flag
     - Description
     - Default
   * - ``-n, --network-id``
     - Network ID (``clstID``) to plot from the DRIVE results file.
     - Required
   * - ``-i, --input, --drive-file``
     - Path to the DRIVE results file (``*.drive_networks.txt`` or ``.gz``).
     - Required
   * - ``--ibd, --ibd-file``
     - Path to the pairwise IBD segments file.
     - Required
   * - ``-t, --target``
     - Target region or position (``chr:start-end`` or ``chr:pos``).
     - Required
   * - ``-o, --output``
     - Output image path (format inferred from extension: ``.png``, ``.svg``, ``.pdf``, etc.). Parent directories are created automatically if missing.
     - Required
   * - ``-f, --format``
     - IBD program format (``hapibd``, ``ilash``, ``germline``, ``rapid``).
     - ``hapibd``
   * - ``-m, --min-cm``
     - Minimum segment length in centimorgans.
     - ``3.0``
   * - ``--segment-overlap``
     - Overlap condition for the target region (``contains`` or ``overlaps``).
     - ``contains``
   * - ``--threads``
     - Number of DuckDB threads used when reading the IBD file.
     - ``5``
   * - ``--max-memory``
     - Optional DuckDB memory limit (e.g., ``10GB``, ``500MB``).
     - ``None``
   * - ``--temp-dir``
     - Optional DuckDB spill directory when ``--max-memory`` is exceeded.
     - ``None``
   * - ``--case-col``
     - Case ID column name in the DRIVE results file.
     - ``None``
   * - ``--exclude-col``
     - Excluded ID column name in the DRIVE results file.
     - ``None``
   * - ``--phenotype-file``
     - External tab-separated phenotype file with unphased IDs.
     - ``None``
   * - ``--phenotype-name``
     - Phenotype column to select when ``--phenotype-file`` has multiple phenotypes.
     - ``None``
   * - ``--title``
     - Title displayed above the plot. Pass ``""`` to omit the title.
     - ``Network <id> IBD Segments``
   * - ``--dpi``
     - Output resolution in DPI for raster formats.
     - ``300``
