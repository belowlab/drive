Network Dendrograms (``dendrogram``)
====================================

The ``drive dendrogram`` subcommand generates hierarchical clustering dendrograms for one or more networks identified by DRIVE using phase-matched pairwise IBD segments.

- Pairwise distances are computed as ``1 / segment_length_cM`` (using ``min_cm / 2`` when a pair does not share a qualifying segment, and ``0`` along the diagonal).
- Clustering is performed with Ward linkage (``scipy.cluster.hierarchy.linkage(..., method="ward")``).
- Each plot is written to ``network_<clstID>_dendrogram.png`` inside the directory specified by ``-o`` / ``--output``.

.. figure:: /assets/images/network_7_dendrogram.png
   :alt: Example dendrogram for simulated Network 7 showing hierarchical clustering of network individuals based on inverse IBD segment length.
   :align: center
   :width: 75%

   Example output for simulated Network 7 generated with ``--title "Network 7 Dendrogram"``.

Example Commands
----------------

Generate a dendrogram for a single network
``````````````````````````````````````````

.. code:: bash

   drive dendrogram \
     -i results.drive_networks.txt \
     --ibd raw_segments.ibd.gz \
     -t 20:4666882-4682236 \
     -n 7 \
     --title "Network 7 Dendrogram" \
     -o ./dendrograms

Generate dendrograms for all networks in a size range
`````````````````````````````````````````````````````

Use ``--generate-all`` instead of ``-n`` / ``--network-id`` to create dendrograms for every network with size between ``--min-network-size`` and ``--max-network-size``.

.. code:: bash

   drive dendrogram \
     -i results.drive_networks.txt \
     --ibd raw_segments.ibd.gz \
     -t 20:4666882-4682236 \
     --generate-all \
     --min-network-size 3 \
     --max-network-size 30 \
     -o ./dendrograms

.. warning::

   ``-n`` / ``--network-id`` and ``--generate-all`` are mutually exclusive, and one of the two is required.

Anonymize IDs and keep intermediate distance matrices
`````````````````````````````````````````````````````

Pass ``--map-ids`` to replace sample IDs on leaf labels with sequential integers (useful for publication figures) and ``--keep-temp`` to save the pairwise distance matrix.

.. code:: bash

   drive dendrogram \
     -i results.drive_networks.txt \
     --ibd raw_segments.ibd.gz \
     -t 20:4666882-4682236 \
     -n 7 \
     --map-ids \
     --keep-temp \
     --font-size 12 \
     -o ./dendrograms

Output Files
------------

Inside the ``--output`` directory, DRIVE writes:

- ``network_<clstID>_dendrogram.png``: dendrogram figure for the network.
- ``network_<clstID>_id_mapping.txt`` *(with ``--map-ids``)*: tab-separated mapping file with ``Original_ID`` and ``Mapped_ID`` columns.
- ``network_<clstID>_temp/network_<clstID>_distance_matrix.txt`` *(with ``--keep-temp``)*: tab-separated pairwise distance matrix used for clustering.

.. note::

   ``drive dendrogram`` currently expects an uncompressed DRIVE results file (``*.drive_networks.txt``). If your results file is gzipped (``*.drive_networks.txt.gz``), decompress it first with ``gunzip``.

Command-Line Options
--------------------

.. list-table::
   :header-rows: 1

   * - Flag
     - Description
     - Default
   * - ``-i, --input``
     - Path to the DRIVE results file (``*.drive_networks.txt``).
     - Required
   * - ``--ibd``
     - Path to the pairwise IBD segments file used during clustering.
     - Required
   * - ``-t, --target``
     - Target region or position (``chr:start-end`` or ``chr:pos``).
     - Required
   * - ``-n, --network-id``
     - Network ID (``clstID``) to generate a dendrogram for (mutually exclusive with ``--generate-all``).
     - Required*
   * - ``--generate-all``
     - Generate dendrograms for all qualifying networks (mutually exclusive with ``--network-id``).
     - ``False``
   * - ``-o, --output``
     - Directory where output dendrograms and optional files are written.
     - ``./``
   * - ``-f, --format``
     - IBD program format (``hapibd``, ``ilash``, ``germline``, ``rapid``).
     - ``hapibd``
   * - ``-m, --min-cm``
     - Minimum centimorgan threshold for filtering IBD segments.
     - ``3``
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
   * - ``--min-network-size``
     - Minimum network size to plot when ``--generate-all`` is used.
     - ``3``
   * - ``--max-network-size``
     - Maximum network size to plot when ``--generate-all`` is used.
     - ``30``
   * - ``--map-ids``
     - Anonymize leaf labels and write ``network_<clstID>_id_mapping.txt``.
     - ``False``
   * - ``--keep-temp``
     - Retain intermediate pairwise distance matrices.
     - ``False``
   * - ``--font-size``
     - Leaf label font size.
     - ``15``
   * - ``--title``
     - Title displayed above the dendrogram.
     - ``test dendrogram``
