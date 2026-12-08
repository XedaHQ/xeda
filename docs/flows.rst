*****
Flows
*****

A flow is a named sequence of steps that one or more tools perform. ``xeda list-flows`` lists the
flows of your installed version. This page explains how flows are organized and how to find your
way around one.

Discovering flows and their settings
====================================

.. code-block:: bash

    xeda list-flows                     # name, category, description, dependencies,
                                        # declared inputs/outputs, what can follow it in a chain
    xeda list-settings <flow>           # every setting: name, type, default, meaning
    xeda list-results <flow>            # every metric the flow writes, with its type and unit

``list-flows`` reports a ``category`` that comes from the base class of the flow:

``simulation``
    Runs a testbench. Adds the settings ``timeout``, ``fail_severity``, ``stop_time``, the
    waveform settings and ``cocotb``.

``fpga_synthesis``
    Builds a design for an FPGA. Adds the ``fpga`` setting to the clock settings. ``fpga`` is a part
    identifier, or a ``board`` name that fills it in. A ``board`` is looked up in the bundled
    database (``xeda list-boards``) or, with ``custom_boards_file``, in your own database: a TOML or
    YAML file, chosen by its suffix (``.toml``, ``.yaml`` or ``.yml``; any other suffix is an
    error). The database maps each board name to its ``fpga``, its name in openFPGALoader
    (``openfpgaloader_board``, optional) and its local pin file. The pin file has the key of the pin
    format of the family: ``lpf``, ``pcf``, ``pdc`` or ``xdc``. A relative ``custom_boards_file``
    resolves against the design directory, and the local pin file of a board resolves against the
    directory of the database file, in either format. Xeda reads a YAML database as YAML 1.2, like
    every other YAML file it reads. A dotted key in an entry is a path, as in a design file:
    ``fpga.part`` and a table ``fpga`` with the key ``part`` mean the same. Giving ``fpga`` as a
    value and also ``fpga.part`` in one entry is an error. A custom board database uses the same
    key rules as a design file (see :ref:`the rules for dotted keys <dotted-keys>`). An entry has
    only the keys ``fpga``, ``openfpgaloader_board``, ``lpf``, ``pcf``, ``pdc`` and ``xdc``. The
    pin file keys and ``openfpgaloader_board`` hold text that is not empty: a file name or a board
    name. Xeda refuses any other key, and a value of these keys that is empty or not text. The
    error names the board, the key and the database file. When a key looks like a misspelling, the
    error suggests the key that it resembles::

        # boards.yaml
        MY_BOARD:
          openfpgaloader_board: ulx3s
          fpga.part: LFE5U-85F-6BG381C
          lpf: my_board.lpf

    The bundled boards have lower-case names, and Xeda finds them by their name in any letter
    case: ``ARTY_A7_100T``, ``arty_a7_100t`` and ``Arty_A7_100T`` select the same board, which
    Xeda stores as ``arty_a7_100t``. The names in your own database are case-sensitive, like file
    names: ``MY_BOARD`` is not found as ``my_board``. An entry with a ``name`` key is an error that
    says to use ``openfpgaloader_board``.

``asic_synthesis``
    Builds a design for a standard-cell process (``dc``). ``dc`` takes the libraries of the
    process in ``target_libraries``. The flow ``dc`` is experimental (see :doc:`stability`).
    Design Compiler reads the numbers of an SDC file and writes the times of its reports in the
    time unit of the main library, and a ``.db`` library does not tell Xeda this unit. Set
    ``library_time_unit`` to it (``1 ps`` for ASAP7; the default is ``1 ns``). Xeda writes the clocks
    and the delays of the generated constraints in this unit, and converts the times that it reads
    from the reports to ns. Your own ``sdc_files`` must use this unit too. Xeda refuses a value that
    no Liberty library has. After the run, Xeda reads ``report_units`` and rejects the results if
    the time unit of the library is another one.

``synthesis``
    Synthesis that the base class does not tie to an FPGA or an ASIC (``yosys`` and
    ``ghdl_synth``).

``other``
    A flow that is none of the above (``bsc``).

A flow has one name, the one that ``list-flows`` shows (``vivado_synth``). Another spelling of it
(``vivado-synth``, ``VivadoSynth``, or ``ghdl`` for ``ghdl_sim``) is an error that suggests the
name. An unrecognized name gets a list of close matches.

.. _flow-verification:

Verification of the built-in flows
==================================

Not every flow has been run against its real tool in an automated way. This table shows what
verifies each built-in flow. The verification is one of these:

``CI, real tool``
    A GitHub Actions workflow runs the flow against the real tool on every change, on Linux x86_64.
    The workflow is named in the table.

``maintainer, real tool``
    The repository has tests that run the real tool, but they are opt-in, and no workflow runs
    them. The maintainer runs them by hand.

``fake tool only``
    The scripts and the report parsers of the flow are tested against recorded or synthetic tool
    output, not against the tool. A flow of this kind can still fail on a real tool for a reason
    that its tests cannot show. Check its results the first time you use it.

.. list-table::
   :header-rows: 1
   :widths: 20 25 55

   * - Flow
     - Tool
     - Verification
   * - ``bsc``
     - bsc
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``bsc_sim``
     - bsc (Bluesim, Verilator, Icarus)
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``dc``
     - Design Compiler
     - fake tool only
   * - ``diamond_synth``
     - Lattice Diamond
     - fake tool only
   * - ``fpga_pack``
     - ecppack, icepack, fpga-as
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml`` (ECP5, iCE40) and the openXC7 workflow (Artix-7). It has no Nexus packer, and the tests check only the refusal.
   * - ``ghdl_sim``
     - GHDL
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``ghdl_synth``
     - GHDL
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``ise_synth``
     - Xilinx ISE
     - fake tool only
   * - ``iverilog``
     - Icarus Verilog
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``modelsim``
     - ModelSim
     - maintainer, real tool: ``XEDA_TESTS_DOCKER`` with ModelSim-Intel Starter 2020.1 (no workflow runs it)
   * - ``nextpnr``
     - nextpnr
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml`` (ECP5, iCE40) and the openXC7 workflow (Artix-7). Fake tool only for Nexus.
   * - ``nvc``
     - NVC
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``openfpgaloader``
     - openFPGALoader
     - fake tool only (the flow needs hardware, and no test starts a real programmer)
   * - ``openroad``
     - OpenROAD
     - CI, real tool: ``openroad.yml``
   * - ``openroad_cts``
     - OpenROAD
     - CI, real tool: ``openroad.yml``
   * - ``openroad_grt``
     - OpenROAD
     - CI, real tool: ``openroad.yml``
   * - ``openroad_place``
     - OpenROAD
     - CI, real tool: ``openroad.yml``
   * - ``quartus``
     - Intel Quartus
     - fake tool only
   * - ``sby``
     - SymbiYosys
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``vcs``
     - Synopsys VCS
     - fake tool only
   * - ``verilator``
     - Verilator
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``vivado_alt_synth``
     - Vivado
     - maintainer, real tool: ``XEDA_TESTS_VIVADO`` (no workflow runs it)
   * - ``vivado_impl``
     - Vivado
     - maintainer, real tool: ``XEDA_TESTS_VIVADO`` (no workflow runs it)
   * - ``vivado_postsynth_sim``
     - Vivado (xsim)
     - maintainer, real tool: ``XEDA_TESTS_VIVADO`` (no workflow runs it)
   * - ``vivado_power``
     - Vivado
     - maintainer, real tool: ``XEDA_TESTS_VIVADO`` (no workflow runs it)
   * - ``vivado_project``
     - Vivado
     - maintainer, real tool: ``XEDA_TESTS_VIVADO`` (no workflow runs it)
   * - ``vivado_sim``
     - Vivado (xsim)
     - maintainer, real tool: ``XEDA_TESTS_VIVADO`` (no workflow runs it)
   * - ``vivado_synth``
     - Vivado
     - maintainer, real tool: ``XEDA_TESTS_VIVADO`` (no workflow runs it)
   * - ``xezim``
     - xezim
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``
   * - ``yosys``
     - Yosys
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml`` and ``openroad.yml`` (ASIC)
   * - ``yosys_fpga``
     - Yosys
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml`` (ECP5, iCE40) and the openXC7 workflow (Artix-7)
   * - ``yosys_sim``
     - Yosys (CXXRTL)
     - CI, real tool: the ``tox`` job on Python 3.15 in ``ci.yml``

The VCS and Questa adapters of the simulation flows are documentation-only too. Nobody has verified
them against a licensed real tool (see `Simulation results`_).

Settings
========

Every flow declares its own settings. A setting can come from eight places. This is the order from
the lowest to the highest precedence:

1. the defaults of the flow
2. the ``flows`` section of your user file, ``config.yaml`` (see :ref:`private-files`)
3. with ``--remote``, the ``flows`` section of the host profile (see :doc:`remote`)
4. the ``flows.<flow_name>`` section of a project file (``xedaproject.yaml``)
5. the ``flows.<flow_name>`` section of the design file
6. the ``flows.<flow_name>`` section of the selected target, if you chose a target with
   ``--target`` (see :ref:`targets`)
7. the ``flows`` section of the project-local file, ``xedaproject.local.yaml`` (see
   :ref:`private-files`)
8. the command line, with ``-s`` or ``--settings``, and then the API, with ``flow_overrides``. The
   ``flow_settings`` argument of ``run()`` and ``plan()`` is the same layer as ``-s``, so messages
   call it "the command line (``-s``) or ``flow_settings``". On the command line, every key starts
   with the flow that it addresses: ``-s nextpnr.seed=7``. The ``flow_settings`` of the API takes
   the same keys, as items or as a table of nodes (``{"nextpnr": {"seed": 7}}``). A key without its
   flow, and a key that starts with ``flows.``, is an error (``unscoped_setting``) that names the
   address to write.

The project file is a layer only for a design that you select from it with ``--design-name``. A
design file that you give as the ``DESIGN`` argument does not get the ``flows`` of a project, nor
the project-local file. It still gets your user file.

A value has the same identity whichever file wrote it: the origin of a value never changes the hash
of a run. A setting that names where installed data lives (``pdk_root``) is no part of the identity
in any layer.

The layers merge key by key. ``-s nextpnr.clock.freq=100MHz`` changes that one clock setting
section from the design file and does not replace the whole section. A higher layer replaces only
the keys that it writes. This holds for a target as well: its value wins over the value of the
design for the same key, and only for the keys that the target writes.

A short form means exactly the table that it stands for, in every merge. A name has one spelling:
a second spelling of a setting (``ncpus``, ``clock``, a bare part number as ``fpga``) is an error
that names the spelling to use. A value that is no table where a table is expected
(``synth: 3``) is an error, whatever a higher layer writes over it.

A flow's settings are written in one place, its own ``flows.<flow_name>`` section in a file, and
on the command line as ``-s <flow_name>.<key>=<value>``, whichever flow's run needs them. For
example, ``-s yosys_fpga.flatten=true`` sets the synthesis that
``nextpnr`` places. ``nextpnr`` has no ``yosys`` section, and using one is an error that names
``flows.yosys_fpga.<key>``. The Vivado simulation and power flows follow the same rule:

* ``vivado_postsynth_sim`` has no ``synth`` section. Using one is an error that names
  ``flows.vivado_synth.<key>``.
* ``vivado_power`` has no ``postsynthsim`` section and none of the simulation settings
  (``elab_debug``, ``saif``, ``stop_time``, ``prerun_time``, ``timeout`` and ``fail_severity``).
  The errors name ``flows.vivado_postsynth_sim.<key>``.
* ``vivado_power`` takes timing activity from ``vivado_postsynth_sim`` by default, which switches
  on the ``timing_sim`` setting of that flow. ``vivado_power`` itself has no ``timing_sim`` setting
  (see :ref:`the functional alternative <power-activity>`).

OpenROAD place and route is a chain of four flows (see `OpenROAD place and route`_). ``openroad``
refuses its removed settings. Each error names the setting to use, or says why there is none.

``-s <flow>.<key>=<value>`` sets a setting of any flow in the run: the requested flow, or one of
its producers. Every key starts with the flow, so a flow keeps its settings when you add a flow to
the chain. A key without a flow is an error (``unscoped_setting``) that gives the address to write:
``-s seed=2`` and ``-s flows.nextpnr.seed=2`` both name ``nextpnr.seed=2`` when the run has
``nextpnr``. A flow that is not part of the run is an error too (``unknown_node``), with a list of
close matches. ``-s`` can also name a default
producer of the requested flow that a source or a binding of the design displaces, and a converter
that could feed it. Xeda checks those settings and then does not use them: it logs ``<flow> is not
part of this run: its settings are unused``. So ``-s bsc.<key>`` is accepted in a run of a
design that has no Bluespec source. A flow of a chain or of a binding is part of the run too. A
design, target or project file can keep a ``flows.<flow>`` section for any flow that Xeda knows, and
Xeda ignores the sections of the flows that do not run. A section of a removed flow is an error.

The flows of the run depend on the design. They are the flows that the plan contains, and the
default producers that a source or a binding of the design displaced. A converter belongs to the
run only when the design has a source that it converts. So ``-s bsc.optimize=true`` is
accepted for a design with Bluespec sources, and refused for a design with Verilog sources only.
The same rule gives the ``did you mean -s <flow>.<key>`` hint for an unknown setting. A
``flows.<flow>`` section of a design, a target or a project file for a flow outside the run is
ignored.

A ``flows`` table maps flow names to mappings of settings, wherever it is written: in a design
file, a target, a project file, on the command line or through the API. ``flows`` is a mapping,
and so is each ``flows.<flow>``. Text, a number or a list in either place is an error that names
the key and where it was written, even when the value is empty. ``-s nextpnr=3`` is an error, and
so is ``flows: []`` in a file. Only the API also accepts
the settings of a flow as a list of ``KEY=VALUE`` text, as ``-s`` does.

``-s`` takes space-separated ``KEY=VALUE`` items. It ends at the next option, or at the first token
that is not ``KEY=VALUE``, so it never takes the design file for a setting. ``--`` ends the
options.

The command line takes dotted keys for nested values, and you can give several at once::

    xeda run vivado_synth examples/vhdl/sqrt/sqrt.yaml -s vivado_synth.clock.period=4.5ns vivado_synth.synth.strategy=Flow_PerfOptimized_high

A key is a value or a table, never both. ``-s yosys.timing=true yosys.timing.x=1`` is an error that names
``timing`` and ``timing.x``, and so is the same pair in the other order. The same holds in a
design file, a target, ``--design-updates`` and a ``flows`` table.

One command line gives a setting one value. If two items set one setting to different values, for
example ``-s nextpnr.fpga.part=A -s nextpnr.fpga.part=B``, Xeda
refuses the run. The error quotes the items as you wrote them and lists every such pair. An item
that you repeat with the same value is one item. Xeda compares the value text as you wrote it, so
``seed=1`` and ``seed=01`` are two values. Settings in different layers (a design file and the
command line) still replace each other, in the order of the list at the start of this section.

.. _opaque-keys:

Some settings hold a dictionary whose keys are names that a tool defines or that a netlist gives.
The run properties of Vivado are an example, and their names contain dots. So are the names of
instances and nets after a flattening, such as ``u_core.reg_1``. A dotted key of such a setting is
one key and not a path into nested tables::

    xeda run vivado_synth examples/vhdl/sqrt/sqrt.yaml -s vivado_synth.set_synth_properties.STEPS.SYNTH_DESIGN.ARGS.MAX_BRAM=0

This sets the one property ``STEPS.SYNTH_DESIGN.ARGS.MAX_BRAM`` of the synthesis run. A design
file, a target, a project file and the API give it in the same way. In a design file, the key
``STEPS.SYNTH_DESIGN.ARGS.MAX_BRAM`` under ``set_synth_properties`` is one property, and the same
name written as nested tables (``STEPS``, then ``SYNTH_DESIGN``, and so on) is the same property.
Each origin gives its names, and the origins merge name by name: a higher origin replaces only the
names that it gives. So ``A`` from a design file and ``A.B`` from ``-s`` are two properties, and
both stay. One origin cannot give both ``A`` and ``A.B``, because it writes a key either as a
value or as a table, as for any setting. ``-s vivado_synth.set_synth_properties.A=1`` and
``-s vivado_synth.set_synth_properties.A.B=2`` are one origin, so Xeda refuses them. A
name with a backslash before a dot (``A\.B``) is refused in every origin, because the names of the
tool have no backslash.
A remote run (``--remote``) gets the table as the local origins merged it, ``A`` and ``A.B``
included.

A name with a space is a quoted shell item::

    xeda run vivado_synth examples/vhdl/sqrt/sqrt.yaml -s "vivado_synth.set_synth_properties.STEPS.SYNTH_DESIGN.ARGS.MORE OPTIONS=-flatten_hierarchy none"

The same holds for a dictionary inside a settings group. The path goes on to the dictionary, and
the rest of the key is one name::

    xeda run openroad design.yaml -s openroad.ir_drop.instance_power.u_core.reg_1=1mW openroad.ndr.assignments.u_core.clk_div=wide

``xeda list-settings --json`` marks these settings with ``"opaque_keys": true``. They are
``set_synth_properties`` and ``set_impl_properties`` of ``vivado_synth`` and the flows that share
its settings, the option tables of ``ise_synth``, and these dictionaries of ``openroad``, which
are keyed by net or instance name: ``ir_drop.nets``, ``ir_drop.vsrc_files``,
``ir_drop.instance_power`` and ``ndr.assignments``. In ``synth.steps`` and ``impl.steps``, and in
a dictionary of tables such as ``ndr.rules``, a dotted key is a path into nested tables. A path
that goes on past the value of a key is an error, as for any setting.

A list setting takes comma-separated text: ``-s vivado_synth.xdc_files=a.xdc,b.xdc``. Each item is read as the
item type of the list. An empty value is the empty list (``-s vivado_synth.xdc_files=``). Text written as a list, such as ``[]`` or ``[a,b]``, is an error
that names these two spellings, because it would be one item and not a list. A setting that also
takes plain text keeps the text as it is. The lists of the ``cocotb`` section (``testcase`` and
``gpi_extra``) take text in the same way.

An unknown setting is an error. A mistyped setting that Xeda ignored silently
would give a result that looks fine and is not what you asked for. For the same reason, a flow has
no setting of its own that it does not use. A flow that cannot honor a setting of a related flow
refuses it and names the flow that has it: ``vivado_project`` runs no simulation, so it refuses
the settings of ``vivado_sim``. The error for a removed setting says "``<name>`` was removed: use
..." and names the replacement, or says why nothing replaces it and tells you to delete the
setting.

Settings shared by every flow
-----------------------------

Every flow accepts the settings below, in addition to its own. The tools of some flows have no
matching option. Such a flow accepts ``nthreads`` or ``lib_paths`` and does nothing with it.

``nthreads``
    The maximum number of threads that the tools may use.

``docker``
    Run the tools of the flow from a container image instead of the local installation. The
    default is ``false``.

``docker_image``
    The container image to run the tools in, instead of the default image of the flow. It has an
    effect only with ``docker: true``.

``verbosity``
    How much the tools say: ``quiet``, ``normal`` (the default), ``verbose`` or ``debug``. Each
    flow passes the level to its tools in the way that the tool allows: ``quiet`` adds the quiet
    option of the tool, ``verbose`` adds its verbose option, and ``debug`` adds its debug option
    or keeps the traces that the flow drops otherwise. The levels are not a scale: each level adds
    only its own options, so ``debug`` does not add the options of ``verbose``. A tool without an
    option for a level runs as it does at ``normal``. The level is part of the settings of the
    run, so a run with another level is another run. ``verbose``, ``quiet`` and ``debug`` were
    three settings before. ``redirect_stdout``, ``print_commands`` and ``console_colors`` are
    gone: where the output of the tools appears is not a setting of a flow.

``lib_paths``
    Additional HDL libraries, as ``(name, path)`` pairs. GHDL, ModelSim, NVC, Icarus Verilog and
    the Vivado simulation flows use them. GHDL, NVC and ``iverilog`` take a relative path as
    relative to the design root.
    GHDL passes ``-P<path>``, where the path is a directory that holds the library. NVC maps a
    named entry to its directory (``--map=<name>:<path>``) and adds an unnamed path to its library
    search path (``-L <path>``), a directory that holds library directories. NVC refuses an entry
    that has a name and no path. ``iverilog`` passes ``-y<path>``, where the path is a directory
    that holds one Verilog file for each module (``<module>.v``). It ignores the name, and it
    refuses an entry that has a name and no path.

``xeda list-settings <flow>`` lists these settings under *Common settings*. Pass ``--no-common``
to see only the settings of the flow itself.

.. _environment:

The environment of tools
------------------------

Every flow has the settings ``env`` and ``inherit_env``. They decide which environment variables
the processes of the flow get. Xeda reads the environment of the caller once, when the launch
starts. Every node of the launch, and every point of a sweep, uses that one copy.

``env``
    A table of variables for the processes of the flow, for example ``NUM_TV: "8"``. A name has
    letters, digits and ``_``, and does not start with a digit. A value is text. The variables are
    part of the identity of the run. A cocotb run refuses an ``env`` variable that it sets itself.

``inherit_env``
    ``true`` by default. It decides whether a process gets the environment of the caller.

A process gets these variables. A later item replaces an earlier item of the same name.

With ``inherit_env: true``:

1. the environment of the caller,
2. the ``env`` table of your private settings files (see :ref:`private-files`),
3. the ``env`` setting of the flow,
4. the variables that the flow sets itself.

With ``inherit_env: false``:

1. from the caller, only the essential variables (``PATH``, ``HOME``, ``USER``, ``LOGNAME``,
   ``SHELL``, ``TMPDIR``, ``TERM``, ``LANG``, ``LC_*``, ``TZ``, ``LD_LIBRARY_PATH`` and
   ``DYLD_LIBRARY_PATH``) and the variables that locate the tool or its license (``XILINX_VIVADO``
   and ``LM_LICENSE_FILE`` for Vivado, for example; each flow declares its own),
2. the ``env`` table of your private settings files,
3. the ``env`` setting of the flow,
4. the variables that the flow sets itself.

A flow that runs in Docker (``docker: true``) also gets the variables that the ``docker`` client
needs to find its daemon (``DOCKER_HOST``, ``DOCKER_CONTEXT``, ``DOCKER_CONFIG`` and
``DOCKER_CERT_PATH``) from the caller. The container is different. It gets ``DISPLAY``
(``host.docker.internal:0``), then the ``env`` table of your private settings files, then the
``env`` setting, then the variables that the flow sets itself. Each of these can replace
``DISPLAY``. Last, ``PWD`` is set to the working directory of the tool in the container. No
variable of the caller enters a container.

The ``PATH`` that a process gets has an order of its own. In front of the ``PATH`` of the caller
(or of your private ``env``) Xeda puts the ``path`` directories of your private settings files, and
then the ``bin`` directory of the newest installed OSS CAD Suite. A flow setting
``env: {PATH: ...}`` replaces the whole value, directories in front included, and a container gets
none of them. See :doc:`tools`.

Neither mode is hermetic. A tool can read a file, a home directory or a program that Xeda does not
track. ``inherit_env: false`` only reduces what the tool receives.

The inherited values that a node uses are evidence for freshness. They are not part of the
identity of the run, so the run directory does not change with them. A changed value makes the node
run again. When a variable is added or removed, the reason for the run names the variable. It never
shows a value. The variables of a shell session, a terminal or a login never count: ``PWD``,
``OLDPWD``, ``SHLVL``, ``_``, ``COLUMNS``, ``LINES``, ``TERM_SESSION_ID``, ``ITERM_SESSION_ID``,
``WINDOWID``, ``TMUX``, ``TMUX_PANE``, ``STY``, ``SSH_AUTH_SOCK``, ``SSH_AGENT_PID``,
``SSH_CLIENT``, ``SSH_CONNECTION``, ``SSH_TTY``, ``XDG_SESSION_ID``, ``XEDA_RUN_ROOT``,
``XEDA_REMOTE``, ``XEDA_LOG_LEVEL`` and ``XEDA_DETAILED_LOGS``. This list is fixed. Any other
inherited variable counts. A notebook kernel, an editor terminal, a plain shell and a CI job usually
have different values for such variables, so each of them may run a node again once.
``results.json`` lists the names of
the inherited variables in ``inherited_variables``. It holds no value.

With ``--remote``, Xeda takes the environment on the host, in the environment of the agent. Xeda
does not send the ``env`` table of your local private settings files to the host. The profile of
the host in ``remotes.yaml`` has its own ``env`` table (see :ref:`remote-profiles`).

.. _quantities:

Physical quantities and units
-----------------------------

A setting that holds a physical measurement takes a number and a unit, such as ``5 ns``. A number
without a unit is an error. It means nothing: ``5`` can be 5 ns, 5 ps or 5 MHz. Xeda never guesses
the unit.

Each such setting has a *kind*. The kind is what the setting measures: a time, a frequency, a
capacitance, a length, a voltage, a resistance or a power. The kind decides which units the setting takes.
``clock.period`` is a time, ``clock.freq`` is a frequency, and ``abc.load`` of ``yosys`` is a
capacitance. ``xeda list-settings <flow>`` shows the kind of a setting in its type column: ``time``
and not ``string``. Its unit column shows the unit that Xeda writes the setting in. The JSON output shows it too (see :ref:`machine-readable-settings`).

Writing a quantity
~~~~~~~~~~~~~~~~~~

A quantity is one number, optional spaces and one unit. Spaces around the whole value do not
matter. The number has an optional sign, digits, an optional decimal point and an optional
exponent. ``10``, ``-2.5``, ``.5`` and ``1e3`` are numbers. Nothing else is a quantity. An
expression such as ``5 ns * 2`` is an error, and so is a digit separator, as in ``1_000 ns``.

In a design file, a quantity is plain text:

.. code-block:: yaml

    # clock-units.yaml
    name: clock_units
    rtl:
      top: top
      sources:
        - top.v
      clock.port: clk
    flows:
      yosys:
        clock.period: 2.5 ns
        liberty:
          - cells.lib
        abc:
          delay_target: 500 ps
          load: 3.9 fF
      nextpnr:
        clock.freq: 400 MHz

A time limit is a quantity too. On a simulation flow, ``timeout: 2 min`` limits the wall-clock
time of each tool run, and ``stop_time: 100 us`` stops the simulation at a simulated time.

In Python, a setting that is a quantity takes text such as ``"10 ns"`` or a ``pint`` quantity such
as ``Quantity(10, "ns")``. Both give the same value and the same run identity. The unit of a pint
quantity must be one of the units of the kind (see below), with its usual meaning: Xeda refuses a
unit such as ``kilosecond``, and a registry that defines a unit again. A setting that is not a
quantity refuses a pint quantity.

In a TOML or a JSON file, write a quantity as a string: ``period = "2.5 ns"``. On the command line,
write the number and the unit without a space. The shell then passes one word, and the item needs
no quotes: ``-s vivado_synth.clock.period=2.5ns``. With a space, quote the whole item:
``-s "vivado_synth.clock.period=2.5 ns"``. Without the quotes, the list of ``-s`` items ends at the unit, and
Xeda reports the unit as an unexpected extra argument, with a hint.

Kinds and units
~~~~~~~~~~~~~~~

Each kind takes the units of its row in this table. You can write a quantity in any of them.
Xeda writes it in the unit of its setting, whatever unit you wrote. That unit is the *unit of the
setting*. It is in the ``unit`` column of ``xeda list-settings``, and the default of the setting
is written in it. A setting that does not name a unit of its own uses the unit of the last column
of the table, the unit of its kind: ``10000 ps`` becomes ``10 ns``. The time limits are written in
seconds and the simulated times and delays in nanoseconds, so ``timeout: 2 min`` becomes
``120 s``, and ``stop_time: 1 us`` becomes ``1000 ns``.

The unit of a setting changes how Xeda writes a value, and nothing else. Two spellings of one value
are one value, and the run identity is the same. Xeda writes the value as a plain decimal, with no
exponent: ``0.00001 ns``. The places that show a setting use this unit: ``settings.json``, the
document of ``xeda run --json`` (the settings that you gave, in the unit of each setting), the
records of the runs, and the messages.

.. list-table::
   :header-rows: 1
   :widths: 18 52 30

   * - Kind
     - Units
     - Unit in ``settings.json``
   * - time
     - ``fs``, ``ps``, ``ns``, ``us``, ``µs``, ``ms``, ``s``, ``min``, ``h``
     - ``ns``
   * - frequency
     - ``Hz``, ``kHz``, ``MHz``, ``GHz``
     - ``MHz``
   * - capacitance
     - ``fF``, ``pF``, ``nF``
     - ``fF``
   * - length
     - ``nm``, ``um``, ``mm``, and ``µm`` with the micro sign (U+00B5)
     - ``um``
   * - voltage
     - ``mV``, ``V``
     - ``V``
   * - resistance
     - ``ohm``, ``kohm``, ``Mohm``
     - ``ohm``
   * - power
     - ``nW``, ``uW``, ``mW``, ``W``, and ``µW`` with the micro sign (U+00B5)
     - ``W``

Units are case-sensitive, as in SI: ``MHz`` is megahertz, and ``mHz`` is millihertz. A unit in the
wrong case is an error that names the right spelling. Xeda takes only the units in the table. A
spelled-out name such as ``nanoseconds`` is an error that lists the units of the kind. A unit
with the prefix ``u`` (micro) can also be written with the micro sign (U+00B5): ``µs`` is ``us``.

Two spellings of one value are the same value. ``10 ns``, ``10000 ps`` and ``0.01 us`` are the
same time. Runs that differ only in such a spelling have the same identity, so Xeda reuses the
results of one for the other. A clock written as a frequency is the same clock as one written as a
period: ``clock.freq: 100 MHz`` is ``clock.period: 10 ns``.

Errors
~~~~~~

Xeda reports a quantity that it cannot read when it plans the run, before any tool starts. The
report names the setting and gives a message. These are the common messages. A number without a
unit, as in ``clock.period: 10``, gives this message:

.. code-block:: text

    `period` needs a unit, such as `10 ns`: a bare number does not mean anything

The message names the setting and writes your number in the unit of that setting. A ``timeout`` is
in seconds, so ``timeout: 180`` gives this message:

.. code-block:: text

    `timeout` needs a unit, such as `180 s`: a bare number does not mean anything

A unit of another kind, as in ``clock.period: 5 MHz``:

.. code-block:: text

    `5 MHz` is a frequency, not a time

A unit in the wrong case, as in ``abc.load: 3.9 ff``:

.. code-block:: text

    unit `ff` in `3.9 ff`: units are case-sensitive, did you mean `fF`?

Text that is no quantity at all, as in ``clock.period: 5 ns * 2`` or ``clock.period: fast``:

.. code-block:: text

    `period`: cannot read `5 ns * 2` as a time: write one number and one unit, such as `10 ns`

A unit that is not in the table, as in ``clock.period: 10 nanoseconds``:

.. code-block:: text

    unknown unit `nanoseconds` in `10 nanoseconds`: a time takes one of fs, ps, ns, us, µs, ms, s, min, h

A value outside the limits of the setting, as in ``clock.period: -1 ns``:

.. code-block:: text

    must be greater than 0 ns, got -1 ns

Settings that are plain numbers
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A setting that holds a plain number takes no unit. These settings hold plain numbers:

* A count: a number of items, bits or steps, or a level, an index or a seed. Examples are an
  iteration limit, a fanout, a verbosity level and a random seed. A count is a whole number.
* A ratio or a fraction: a number with no unit that is not a count. Examples are a utilization of
  ``0.5``, a duty cycle and the weight of a term in a placer.
* A percentage. The name of such a setting ends in ``_percent``, and ``5`` means 5 percent.
* A size of data. The description of the setting names the unit. For example, ``fsdb_size_limit``
  of ``vcs`` is in megabytes, and ``offset`` of ``openfpgaloader`` is in bytes.
* A value in the units of the library. The description of such a setting says "in the units of the
  library". Only the Liberty file of the library knows the unit, for example ``ns`` or ``ps`` for a
  time. Xeda passes the number to the tool as it is.

Settings of the design-space search
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The settings of ``xeda dse`` follow the same rules. A duration or a frequency takes a unit:
``max_runtime`` (``12 h``), ``round_timeout`` (``90 min``), ``initial_frequency_low`` and
``initial_frequency_high`` (``100 MHz``), ``frequency_resolution``, ``frequency_delta`` and
``variation_increase_threshold``. The options ``--initial-frequency-low`` and
``--initial-frequency-high`` take the same text. The other numbers are counts: ``max_workers``,
``max_failed_rounds``, ``max_failed_rounds_with_best``, ``initial_variation_count``,
``max_unimproved_rounds`` and ``max_luts``. A *round* is one batch of points that the optimizer
asks for. ``max_luts: 0`` allows no LUT; leave it unset for no limit.

The search ranks its points by the ``fmax`` metric of the explored flow. For ``ise_synth`` and
``dc`` this metric is the estimate of synthesis, not routed timing. With ``nextpnr``, the synthesis
flow ``yosys_fpga`` runs again for each frequency, because the clock is a shared setting that
changes its identity. Each point therefore costs a synthesis run.

A ``variations`` value given on the command line (``--dse-settings variations.seed=1,2``) is a
comma-separated list. Xeda reads each item as the type of the setting, and checks every value of
every variation before it starts any run.

.. _settings-groups:

Settings groups and tiers
-------------------------

A flow with many tool options groups its settings by the command or pass of the tool that they
control. A group is a table of settings, and a group can hold another group. ``xeda list-settings
<flow>`` lists every setting of a group under its dotted name, for example
``<group>.<subgroup>.<setting>``. That name is the key that you give on the command line and in a
file. The ``yosys`` flow groups its standard-cell settings, such as ``abc.strategy``,
``arithmetic.adder_map`` and ``finish.tie_cells`` (see :ref:`yosys-standard-cell-mapping`).

On the command line, give a dotted key to ``-s``. In a design file, a target or a project file, give
the same setting as nested tables or as a dotted key. The two spellings mean the same setting, and
the usual rules for layers and dotted keys hold (see :ref:`the rules for dotted keys
<dotted-keys>`)::

    xeda run yosys design.yaml -s yosys.abc.strategy=speed -s yosys.sequential.clock_gating.enabled=true

.. code-block:: yaml

    flows:
      yosys:
        sequential:
          clock_gating:
            enabled: true
        # or, with the same meaning:
        sequential.clock_gating.enabled: true

A group takes the same values and gives the same errors as a setting that is not in a group. An
unknown name is an error. When only the case of a name is wrong, the error names the spelling that
exists.

Tiers
~~~~~

Every setting in a group has a tier that says how often a user needs it:

``common``
    The settings that most users set. They come first in a listing.

``advanced``
    Settings for a user who tunes a result.

``expert``
    Settings that follow an option of the tool closely. Most users never set them.

A tier is documentation. It decides where a setting appears in a listing and never what Xeda
accepts: a setting of any tier takes the same values, and a setting of any tier can be set. A
setting outside a group has no tier of its own, and a listing treats it as ``common``.

The tier ``common`` is not the key ``common`` of a listing, which marks the settings that every flow
accepts. The tier says how often a user needs a setting. The key says which flows accept it.

``xeda list-settings <flow> --tier advanced`` shows the settings up to that tier: ``common`` and
``advanced``. ``--tier expert`` shows all of them, which is also the default. The table lists the
``common`` settings first, including the settings outside a group, then a table for each other
tier, and then the settings that every flow accepts. ``--json`` and ``--format`` show the same
settings, and each entry has ``tier`` and ``group`` keys (see :ref:`machine-readable-settings`).

Switchable groups
~~~~~~~~~~~~~~~~~

A group that the tool can skip has the setting ``enabled`` as its first setting. When ``enabled``
is true and you set nothing else in the group, the tool runs the step with its own defaults. When
``enabled`` is false, the tool does not use that option or step. Xeda renders only the flag of
``enabled``, if the group has one, so no other value of the group reaches the tool. Xeda refuses
such a value when it plans the run. The error names each setting that has a value and
``<group>.enabled``. To switch the option or step on again, set ``enabled`` to true or take the
other values out. Xeda compares a setting with the default of the group, so a value that equals the
default is not an error.

Defaults from the platform
~~~~~~~~~~~~~~~~~~~~~~~~~~

A setting whose default depends on the platform has the default ``null``. ``null`` means that the
value of the platform applies. The listing shows ``null``, and the flow takes the value from the
platform when it runs. A value that you set replaces the value of the platform. Some settings name
the platform's value with a word instead of ``null``. In ``yosys``, ``arithmetic.adder_map``,
``sequential.latch_map`` and ``sequential.clockgate_map`` take ``platform``. The
:ref:`yosys-standard-cell-mapping` section lists these settings.

Extra arguments
~~~~~~~~~~~~~~~

A group that wraps a command of a tool can have the setting ``extra_args``. It is a list of
arguments for flags that have no setting of their own. The list is not free text:

* Each flag in the list must be on the list of flags that the group allows. A flag that is not on
  the list is an error, and the error shows the flags that the group allows.
* A flag that a setting of the group controls is an error. The error names that setting, and you
  set it there.
* A value follows its flag in the list. The first item must be a flag.
* An item is a flag when it starts with ``-`` and a letter or an underscore. Any other item is a
  value. ``-0.5`` is a negative number, not a flag.

Xeda checks all of this when it plans the run, before any tool starts. Each item reaches the tool
as one word, with the quoting that the tool needs. ``-s <flow>.<group>.extra_args=-flag,value`` gives the
list ``-flag``, ``value``, because a list takes comma-separated text.

Producers and consumers
=======================

A flow can declare that it needs the output of another flow. The flow that makes the output is the
producer, and the flow that reads it is the consumer. ``xeda list-flows`` shows the producers of a
flow under *Depends on*, and Xeda runs them first. You ask only for the flow that you want. To
name the stages yourself, see :ref:`flow-chains`.

.. code-block:: text

    yosys_fpga  ->  nextpnr  ->  fpga_pack  ->  openfpgaloader
    yosys_fpga  ->  vivado_impl
    vivado_synth  ->  vivado_postsynth_sim  ->  vivado_power

A producer runs in its own run directory, a sibling of the run directory of its consumer. Its
settings are those of its own section (``flows.yosys_fpga``), and you set them on the command line
with ``-s <flow>.<setting>``. For example, to change how the synthesis stage behaves while
you run ``openfpgaloader``::

    xeda run openfpgaloader blinky.yaml -s yosys_fpga.flatten=true

Some flows declare inputs and outputs (``xeda list-flows --json`` shows them). ``nextpnr`` reads a
``netlist``, by default the one that ``yosys_fpga`` writes. A source of type ``JsonNetlist`` in
``rtl.sources`` supplies that input instead and skips the synthesis:

.. code-block:: yaml

    rtl:
      sources:
        - {file: "top.json", type: JsonNetlist}
      top: top

A listed netlist is your statement of what it is. Xeda does not parse it or compare it with
``platform``, ``liberty`` or ``fpga`` (see :ref:`the rule for a listed netlist <listed-netlist>`).

Xeda resolves the declared producers and their settings before anything runs. A scalar input
needs exactly one matching source. A source or a binding (a chain, or ``flows.<flow>.inputs``)
can displace a default producer. A displaced producer is not part of the run, its settings are
unused, and planning logs each such section. The open FPGA flows declare ``yosys_fpga.netlist``
(enabled by ``netlist_json``) and ``nextpnr.config`` (the selected ECP5 ``textcfg``, iCE40 ``asc``
or Nexus and Xilinx ``fasm``). ``yosys_fpga`` also declares ``netlist_edif``, which ``vivado_impl``
reads (see :ref:`vivado-impl`). ``fpga_pack`` packs that configuration, or a typed ``EcpConfig``,
``IceAsc`` or ``Fasm`` source, into its ``bitstream`` output. ``openfpgaloader`` programs that
bitstream, or a typed ``Bitstream`` source, and declares no output. A missing or stale enabled
configuration fails the run, and disabled outputs are omitted. The flow sets the output paths, and
Xeda verifies them and records them with content digests in ``results.json``. Consumers get only
those checked records, for producers that ran now and producers that Xeda reused.

Along a declared edge, shared settings (``fpga``, ``board``, ``custom_boards_file``, ``clocks``,
``prjxray_db``, ``platform``, ``corner``, ``dont_use_cells``, ``platform_file``, ``liberty``, ``pdk_provider``,
``pdk_version``, ``pdk_root``, ``hierarchical``, ``wire_rc`` and ``out_of_context``) must agree where both endpoints
declare them. A ``platform`` is
the name of a bundled platform. ``platform_file`` and ``pdk_root`` are paths: Xeda compares them by
the resolved path, and a relative path is relative to the design root. Xeda compares a ``corner``
by its name. Xeda compares ``liberty`` as a list of resolved paths in order, so the same files in
another order disagree. When ``pdk_provider`` or ``pdk_version`` is unset, Xeda fills it in from the platform
before it hashes any node, so the version of the PDK is part of the identity of every node in the
group. ``pdk_root`` is not. It tells where the files are, and the same files in another place are
the same run. ``hierarchical`` and ``wire_rc`` belong to the OpenROAD flows only: an OpenROAD
database stores neither the way it was read nor the wire resistance and capacitance, so every flow
of a chain must use the same values. Xeda compares ``wire_rc`` leaf by leaf (``wire_rc.signal_layer``,
``wire_rc.layers.metal2``). A leaf given on one node applies to both, and disjoint leaves
combine. Different
values for the same leaf fail before anything runs, and the error names both files and sections.
An example is ``flows.nextpnr.fpga.part`` in a project and ``flows.yosys_fpga.fpga.part`` in a
design. A command-line leaf (``-s yosys_fpga.fpga.part=...``) wins
for the connected group and keeps the unrelated leaves. API overrides keep their own origin with
the highest precedence. Within each node, the normal precedence of the layers still applies.

A flow that reads the outputs of a completed producer holds a verified shared lease on the run
directory of that producer until its own launch ends. Another Xeda process that cleans, rebuilds
or scrubs the producer waits (POSIX only). Missing or changed completion evidence refuses the
hand-over.

Planning without running
------------------------

``xeda run nextpnr blinky.yaml --dry-run`` prints the immutable plan that the launcher would
execute: the producers first, the directories, the identity of each node, the source or producer of
each declared input, the optional outputs that are switched on for consumers and the deliveries. Add ``--json`` for a document
(see :doc:`machine-readable`). A line under each node, such as ``tool: yosys -> /usr/bin/yosys``,
says whether the main program of the flow is on the ``PATH`` that the node would get: the
``path`` directories, the selected tool suite and the ``env`` of the flow count. The line is
``tool: yosys missing`` when the program is not there, and ``tool: yosys unknown (container not
inspected)`` for a flow in Docker, or ``tool: ./x unknown (relative path)`` for a main program given as a
relative path. The check starts no process and never refuses a plan. With
``--remote``, the host does the check. A dry run starts no tool and changes no run root, marker, lock or
delivery, except that it fetches the Git dependencies of the design (see
:ref:`git-dependencies`). Planning fails for invalid settings, for a device or family that a flow
does not support, for shared-setting conflicts, and for any configuration that the settings of a
flow and the design rule out.

Xeda first refuses a request that the declarations of the design already rule out, before a
generator runs (see :ref:`generators`). A plan never runs a generator: a node that reads generated
sources is ``unknown`` until the storage of the generator is current. A plan fetches the Git
dependencies of the design into the run root, after the checks that need no value of a dependency
(see :ref:`git-dependencies`). It is the one case in which a plan writes (``Workspace.plan`` of the
library also says what each node would do). Planning does not call ``init()`` of a flow. With ``--remote``, the
host makes the plan (see :doc:`remote`).

The plan also says what a run would do with each flow. The state is ``fresh`` (Xeda reuses the
result), ``stale: <reason>`` (the flow runs, for the reason that the log would give),
``unknown: <reason>``, ``rejected: <message>`` (the checks rejected the last run, and the
launch reports that rejection and does not run the flow) or ``blocked: <reason>`` (a producer is
``rejected`` or blocked, so the flow does not run). For example, the state is
``unknown: depends on yosys_fpga`` when a producer would run first, because the answer then depends
on what that run hands over. The dry run reads the run directories and writes nothing, so after an
edit it shows what will run and why. See :doc:`run-directories`.

Runs are make-like by default. Xeda skips a producer whose trace still matches what it would
consume now and reuses its recorded results. ``--rebuild-all`` runs every flow. See
:doc:`run-directories`.

Xeda judges a flow on the files that its producers handed over, and not on their runs. If a
producer ran again and the outputs that a flow takes from it have the same content as the ones the
flow consumed, the flow is up to date, and the log says so. ``nextpnr`` also accepts a netlist
that differs from the one it placed only in the ``src`` attributes of the JSON netlist of Yosys,
which hold the file and line each object came from. When you add a comment above the logic,
``yosys_fpga`` runs again, and ``nextpnr`` and ``fpga_pack`` stay up to date. The reports of such
a ``nextpnr`` run cite the source locations of the netlist that it placed. A change to any other
part of the netlist, the Yosys version included, runs ``nextpnr`` again. So does any change when a
Python hook (``pre_pack``, ``pre_place``, ``pre_route``, ``post_route`` or ``py_script``) is set,
because a hook can read the source locations.

.. _flow-chains:

Flow chains and input bindings
==============================

``xeda run`` also takes a chain of flows joined by ``+``. You ask for the last flow, and each flow
before it supplies the inputs of the next one:

.. code-block:: bash

    xeda run yosys_fpga+nextpnr+fpga_pack design.yaml

This is the build that ``xeda run fpga_pack design.yaml`` already gives by default, so a chain is
for naming the stages yourself: to pick an alternative producer, to override a saved binding, or
to see in one line what a request will run. ``xeda run fpga_pack+openfpgaloader design.yaml``
builds the bitstream and then programs it.

A link ``a+b`` may pass through the flows between them: when the inputs of ``b`` come, through their
default producers, from ``a``, Xeda plans those flows as it would for ``b`` alone.
``yosys_fpga+fpga_pack`` runs ``nextpnr`` in between:

.. code-block:: bash

    xeda run yosys_fpga+fpga_pack design.yaml

The link binds the inputs that ``a`` feeds: here the ``netlist`` of ``nextpnr``. With ``a.output``,
each of those inputs must take that output. A flow that a link passes through cannot appear
elsewhere in the chain, so ``yosys_fpga+fpga_pack+nextpnr`` is refused. A source or a binding that
takes a flow that a link passes through out of the plan is refused too, because the plan would no
longer be that of ``b`` alone.

Rules for chains
----------------

* ``+`` is the only separator, and each flow may appear once. Name a flow as anywhere else.
  ``FLOW.OUTPUT`` names one output of a producer that has
  several: ``nextpnr.config+fpga_pack``. An output name matches ``[a-z][a-z0-9_]*``. A name that
  is no flow name is an error that names the flow to use, so ``vivado-synth`` suggests
  ``vivado_synth``.
* ``,`` and ``@`` are reserved for later and are errors now: ``,`` for several chains
  (``several_roots_unsupported``) and ``@`` after a flow (``invalid_chain``). So are an empty
  element (``yosys_fpga+``) and a malformed output name.
* A flow supplies every compatible required input of the next one, or the inputs that it feeds in
  the plan of the next one when the link passes through flows. Optional inputs are not bound. An
  output that fits no such input, or two outputs that fit, is an error that names the choices. When
  another output of the producer fixes the pair, the error suggests it:
  ``yosys_fpga.netlist_edif+fpga_pack`` suggests ``yosys_fpga+fpga_pack`` and
  ``yosys_fpga.netlist+fpga_pack``. Nothing searches all flows, so a refusal with no such output has
  no suggestion.
* A flow that programs a device (``openfpgaloader``) can only end a chain. An action may come
  before another flow only if it declares an output and the next flow reads that output. No
  built-in action declares an output, so each of them ends a chain.
* Only flows that declare their outputs can start a link: those with a nonempty ``outputs`` in
  ``xeda list-flows --json``. Today these are ``bsc``, ``ghdl_synth``, ``yosys_fpga``, ``nextpnr``,
  ``fpga_pack``, ``yosys``, the OpenROAD stages, ``vivado_synth``, ``vivado_alt_synth``,
  ``vivado_impl`` and ``vivado_postsynth_sim``. A flow that declares none (``bsc_sim``, ``vivado_project``,
  ``vivado_sim``, ``openfpgaloader``, ``vivado_power`` and others) ends a chain. A chain through
  it is refused: no output fits an input, or the flow after it takes no required input. No stage
  is ever fed by reading the ``artifacts`` of another flow.
* ``xeda list-flows`` shows, for each declared flow, what it takes and makes and which flows can
  come after it (in JSON: ``can_precede`` and ``can_follow``). A flow that follows through other
  flows is shown with them, for example ``fpga_pack (through nextpnr)``. Shell completion offers
  only the flows that can follow the chain typed so far: first the flows that follow directly, then
  the flows that follow through other flows.

Completion returns the whole token, so ``<TAB>`` after a prefix extends the chain:

.. code-block:: text

    xeda run yosys_fpga+ne<TAB>      ->  yosys_fpga+nextpnr
    xeda run fpga_pack+<TAB>         ->  fpga_pack+openfpgaloader
    xeda run openfpgaloader+<TAB>    ->  (nothing: a programmer can only end a chain)

``-s <flow>.<key>=<value>`` sets any flow of the chain. A flow that is not in the run is an error with a list of close matches. A
flow's settings are written in one place, its ``flows.<flow>`` section, whether the flow runs
because you named it or because it is the default producer of another flow:

.. code-block:: bash

    xeda run yosys_fpga+nextpnr+fpga_pack design.yaml -s nextpnr.seed=2 yosys_fpga.flatten=true

Shared settings (``fpga``, ``board``, ``clocks`` and others) that are given at any one node apply
to every node along the edges of the chain. Two different values in files are a conflict that
names both nodes and their files, and a command-line value wins for the whole group. A flow that is
not part of the run gives no shared setting. For example, ``vivado_synth+openfpgaloader`` replaces
the default producers of the programmer, so a device written only in ``flows.yosys_fpga`` reaches
neither node. Write the device for a flow of the chain (``flows.vivado_synth.fpga.part``, or a
``board`` for ``openfpgaloader``), or give ``-s <flow>.fpga.part=<part>`` for a flow of the chain. The error that a flow needs
``fpga`` names each section that gives it without reaching the flow.

The exit status follows the ``outcome`` of the launch, which an error of the whole launch, such as a
failed delivery, can make ``failed`` after the last flow passed. ``--json`` lists every flow of
the plan in ``nodes``, with its record and its ``outcome`` (``roots`` names the last flow). A flow
that Xeda planned but never started after a failure is ``blocked`` or ``skipped`` (see
:doc:`machine-readable`). ``--outputs-to`` delivers the outputs of the last flow, and
only after the whole chain succeeded. A chain that ends at ``openfpgaloader`` has no outputs to
deliver, so ``--outputs-to`` is refused before anything runs. The error names the setting that
delivers the bitstream (``-s vivado_synth.bitstream=$PWD/<file>``). ``--dry-run`` shows the
graph and runs no tool.

Deliveries
----------

Three things ask Xeda to copy a file to a place that you name: a deliverable setting that you give
a location, ``--outputs-to`` for the outputs of the last flow, and ``outputs_to`` in the
``generator`` of a design for the generated sources (see :doc:`design-file`). They are one
mechanism. Xeda copies at the end of a launch that passed, and never after a failure. It replaces a
copy that it made and that is unchanged. A file in the way that is not such a copy needs your
answer, or ``--overwrite-outputs``. Xeda never copies onto an input of the launch, into a
directory that a setting reads, into a run root, over a directory, or through a symbolic link, and
no two deliveries of a launch go to one file. It also never copies to a place where an entry of the
design's sources (``rtl.sources``, ``tb.sources`` or the ``sources`` of the generator) would read
the file, because the file would become a source of the next run. The error names the entry. A link to a directory
in the design tree does not hide it: Xeda compares the entry and the destination as written and with
the links resolved. All
this is checked before any tool runs, as far as the destinations are known then. A destination is
no part of the identity of a run.

Input sources and saved bindings
--------------------------------

Every declared input has one origin, chosen in this order:

1. an explicit binding: a chain link or a saved ``inputs`` entry (below)
2. otherwise a typed source in ``rtl.sources``, in source order. A ``JsonNetlist`` supplies the
   ``netlist`` of ``nextpnr``, and no synthesis runs. A netlist that you list is your statement of
   what it is: Xeda does not parse it or compare it with the platform (see
   :ref:`the rule for a listed netlist <listed-netlist>`).
3. otherwise the default producer of the input (``yosys_fpga`` for the ``netlist`` of
   ``nextpnr``)

A typed source names its kind (``{file: "top.json", type: JsonNetlist}``; ``xeda design-schema``
lists the kinds), and a source never mixes with a producer for one input. A binding is saved in a
design file or a project file under ``flows.<consumer>.inputs``. It names a producer by flow name,
optionally with its output (``yosys_fpga.netlist``). It is a reference to the output of a flow and
never a file path. To give an external file, use a typed source. A list input takes an ordered
list of references.

.. code-block:: yaml

    # routed_demo.yaml
    name: routed_demo
    rtl:
      sources:
        - "top.v"
      top: top
    flows:
      nextpnr:
        fpga.part: LFE5U-85F-6BG381C
        inputs:
          netlist: yosys_fpga.netlist
      fpga_pack:
        inputs:
          config: nextpnr.config

These bindings say what the defaults say, so the plan and every hash are those of the file without
them. They matter when they differ from what the sources or the defaults would choose:

.. code-block:: yaml

    # prebuilt_demo.yaml
    name: prebuilt_demo
    rtl:
      top: top
      sources:
        - top.v
        - file: top.json
          type: JsonNetlist
    flows:
      nextpnr:
        fpga:
          part: LFE5U-85F-6BG381C

With this file, Xeda uses the source unless something binds the input. A saved
``netlist: yosys_fpga`` binds it, and so does a chain:

.. code-block:: bash

    xeda run nextpnr prebuilt_demo.yaml                 # reads top.json, runs no synthesis
    xeda run yosys_fpga+nextpnr prebuilt_demo.yaml      # synthesizes anyway

``--dry-run`` shows which origin each input has and, for a saved binding, the file and section it
came from.

``inputs`` is wiring that the resolver reads. It is not a setting of the flow: it does not appear
in ``xeda list-settings`` and is no part of the ``settings.json`` of a flow or of the design hash.
Xeda splits it out of each origin before it validates the settings, so ``flows.nextpnr.inputs``
never collides with a ``nextpnr`` setting. Where the inputs of a node come from does change its
identity: the same flow with the same settings has another hashed run directory when another
producer feeds it (see :doc:`run-directories`).

Related inputs
--------------

Some inputs of one flow belong together. ``vivado_postsynth_sim`` reads a netlist and the SDF file
that annotates it, so its ``netlist``, ``netlist_timing`` and ``sdf`` have to come from one
producer. ``vivado_power`` reports power on a routed checkpoint with the activity of a simulation,
so its ``checkpoint`` has to come from the synthesis whose netlist that simulation read. A flow
declares such a relation on the input. ``xeda list-flows --json`` shows it as ``same_producer_as``,
with ``via`` when the relation goes through the flow that makes the other input. Xeda refuses a
plan that takes related inputs from different producers, before anything runs. The error names the
inputs, where each comes from and the ``-s <flow>.inputs.<input>=<producer>.<output>``
bindings that make them agree. The rule compares what Xeda generates. A file that you list in
``rtl.sources`` is your own choice and is not compared.

The chain check looks at declarations only. It lists ``vivado_alt_synth`` before ``vivado_power``,
and ``vivado_alt_synth.checkpoint_route+vivado_power`` passes it, but planning then refuses that
chain until the inputs of the simulation are bound too. To report power on the alternative
synthesis, bind the inputs of both flows to it:

.. code-block:: yaml

    # alt_power.yaml
    name: alt_power
    rtl:
      sources:
        - "top.v"
      top: top
      clock.port: clk
    tb:
      sources:
        - "tb.sv"
      top: tb
      uut: dut
    flows:
      vivado_alt_synth:
        fpga.part: xc7a35tcpg236-1
        clock.period: 5 ns
      vivado_postsynth_sim:
        inputs:
          netlist: vivado_alt_synth.netlist
          netlist_timing: vivado_alt_synth.netlist_timing
          sdf: vivado_alt_synth.sdf
      vivado_power:
        inputs:
          checkpoint: vivado_alt_synth.checkpoint_route

.. _power-activity:

Power from a functional simulation
----------------------------------

``vivado_power`` takes the activity of a timing simulation by default
(``vivado_postsynth_sim.timing_saif``). Vivado can also estimate power from the activity of a
functional simulation of the netlist. That simulation is faster and has none of the problems of a
timing simulation, but the estimate is less accurate. Bind the ``activity`` input to the ``saif``
output of the simulation to ask for it. ``vivado_power`` has no ``timing_sim`` setting, so the
binding is the only switch:

.. code-block:: yaml

    # power_functional.yaml
    name: power_functional
    rtl:
      sources:
        - "top.v"
      top: top
      clock.port: clk
    tb:
      sources:
        - "tb.sv"
      top: tb
      uut: dut
    flows:
      vivado_synth:
        fpga.part: xc7a35tcpg236-1
        clock.period: 5 ns
      vivado_power:
        inputs:
          activity: vivado_postsynth_sim.saif

The same binding on the command line is
``-s vivado_power.inputs.activity=vivado_postsynth_sim.saif``.

Where a binding can be given
----------------------------

From the lowest rank to the highest, you can give a binding in a project file, in the design file,
on the command line and through the API. On the command line, use a chain,
``-s <consumer>.inputs.<input>=<reference>``. A higher rank replaces a lower one input by input. A chain is command-line input,
so it replaces a binding saved in a design or project for the same input, and the plan says so
(``overridden``). A chain and an explicit command-line or API binding of the same input are an
error, even when they are equal. Xeda reports the error before it checks either binding:

.. code-block:: text

    The chain position 1 (yosys_fpga) -> 2 (nextpnr) binds input 'netlist'; the command line (`-s`)
    or `flow_settings`: nextpnr.inputs.netlist also binds that input. Give the binding in one
    place, even when equal.

A project file given with ``--xedaproject project.yaml`` holds the same ``flows.<flow>.inputs``
sections, below those of a design that you select from it with ``--design-name``:

.. code-block:: yaml

    # project.yaml
    flows:
      nextpnr:
        inputs:
          netlist: yosys_fpga

``xeda dse`` refuses a chain and any binding that the request reaches, before it starts a worker.
It ignores a binding saved for a flow that the request does not reach. A remote run takes chains
and bindings (see :doc:`remote`).

What is supported today
-----------------------

Chains cover the open FPGA flows (``yosys_fpga``, ``nextpnr``, ``fpga_pack`` and
``openfpgaloader``). ``yosys_fpga`` and ``nextpnr`` work for ECP5, iCE40, Nexus and Xilinx 7-series.
``fpga_pack`` packs ECP5, iCE40 and Xilinx 7-series, and it has no packer for Nexus. The build-only
chain ``yosys_fpga+nextpnr+fpga_pack`` runs no programmer and touches no hardware. Only a chain that
ends at ``openfpgaloader`` programs a device. The test suite runs these chains against fake tools
and never starts a real programmer.

Chains that go through ``vivado_project`` or ``vivado_sim`` are not available yet. Xeda refuses the
command below today. The error starts with ``Flow `yosys_fpga` has no compatible output for a
required input of `vivado_project```. These chains need the flows to declare their outputs, and
example designs and targets that use them:

.. code-block:: bash

    # not available yet
    xeda run yosys_fpga+vivado_project knight.yaml

``vivado_synth``, ``vivado_alt_synth`` and ``vivado_impl`` declare their outputs, each switched on
by its own setting (``write_netlist``, ``write_timing_netlist``, ``write_checkpoint`` and
``bitstream``). So ``vivado_synth+openfpgaloader`` is a chain: the loader switches ``bitstream``
on. It needs the ``fpga`` of the design and a clock, and it programs a device, so plan it with
``--dry-run``.

Every flow that reads design sources has the input ``design``. It takes the design that ``bsc``
derives from a Bluespec design (see `Converted designs`_), and no other flow supplies it. A flow
that reads no design sources (``nextpnr``, for example) has no such input, and a binding for it
is refused.

Formal property checks with SymbiYosys
======================================

The ``sby`` flow runs SymbiYosys (SBY) on one RTL design. The ``mode`` setting names the analysis.
It is required, and it has no default:

- ``bmc``: bounded model checking. It searches for a failing assertion within ``depth`` steps. A
  pass covers only those steps. It is not a proof.
- ``cover``: a bounded search for a trace that reaches each cover statement within ``depth``
  steps. It checks no assertions.
- ``prove``: a proof that every assertion holds for all time, by the IC3 engine of rIC3.

The ``depth`` setting is the number of steps of ``bmc`` and ``cover``. It defaults to 20, or to 40
with ``multiclock``. ``prove`` has no depth: SBY gives none to rIC3, so Xeda
refuses ``depth`` for ``prove``. It does not ignore it.

Sources and language
--------------------

The ``rtl.top`` setting is required. It names the formal harness. Its sources hold the design under
test, the assertions, assumptions and cover statements, and the clock, reset and initial state that
the proof assumes. Xeda adds none of these.

Verilog and SystemVerilog sources are read by yosys-slang with ``FORMAL`` defined and ``SYNTHESIS``
undefined. Xeda sets both, so ``rtl.defines`` must not name them. VHDL sources are read by the GHDL
Yosys plugin, which also reads PSL in comments. A design cannot mix VHDL with Verilog or
SystemVerilog, and the Synopsys packages of VHDL (``language.vhdl.synopsys``) are refused.

The flow stages each source under its path relative to the design root. A generated source that
the generator writes in the design tree has the same path, wherever the run root is. So a relative
``include`` and a memory file that the HDL names relative to the design root resolve as they do in
the design. A file in the storage of a generator has no place in the tree, and the flow stages it
in ``xeda_generated/``. A dependency in the design tree keeps its path. A Git dependency, or a local
dependency outside the design tree, is staged in ``xeda_dependencies/<number>/``, so a relative
``include`` works within that dependency but not across it. The flow refuses a written source that
lies outside the design root and every dependency. It also refuses a path that holds a character
other than a letter, a digit or one of ``_ . + - /``, a path that starts with ``-`` or ``+``, two
paths that differ only in case, two files with one name, and a name of the design tree in
``xeda_generated`` or ``xeda_dependencies``, in any letter case. Rename the file.

``rtl.defines`` and ``rtl.parameters`` reach the task as one word each. A value that holds
whitespace, ``#``, ``;`` or, in a string parameter, ``"`` is refused. Parameters apply to the top
only. A parameter name that the top does not have fails the run, and the error names it. Slang
ignores such a name in ``-G``, so for Verilog and SystemVerilog the task adds a second root to the
compilation. It assigns each parameter to the top by name, which slang checks, and
``hierarchy -top`` removes it before the checks. The root is the file ``xeda_sby_parameters.sv`` in
the design root. A source with that path, in any letter case and of any type, would replace it, so
the flow refuses it. GHDL refuses an unknown generic itself.

In Verilog and SystemVerilog, a string parameter that reads as a number, a boolean (``true`` or
``false``, in any case) or a based literal such as ``8'hff`` is refused. The command line gives
every value as text. So ``--design-updates rtl.parameters.OK=0`` reaches the design as a string,
not as zero, and a check on ``OK`` can pass when it should fail. Give such a value as a typed YAML
value in the design file, such as ``OK: 0``. A sized binary literal such as ``4'b0101`` is
accepted. VHDL generics are not refused, because GHDL reads their text by the type of the generic.

``timeout`` takes a whole number of seconds, such as ``10 min``. Xeda does not round it. A task that
reaches the limit ends with the status TIMEOUT, and the run fails. No mode needs a ``timeout``.
A ``prove`` has no bound, so it can run for a long time; Ctrl-C stops it and every program that SBY
started, as in every flow.

Properties that the frontend reads
----------------------------------

Slang reads a concurrent assertion, assumption or cover statement only in the form
``[disable iff (c)] <boolean>``. It refuses ``|->``, ``|=>``, ``##``, a named ``property``, a
``sequence``, ``default clocking`` and ``restrict``. Write such a property as a Boolean check on
``$past`` or on a register. A design from CIRCT can lower a flat ``a |-> b`` before Yosys reads it,
with ``firtool --hw-pass-plugin='hw.module(lower-ltl-to-core)'``.

The flow refuses ``default disable iff``, because the frontend ignores it. An assumption or a cover
statement would then hold during reset. Write ``disable iff (...)`` on each property. The check
reads the source text, without comments and strings. So it also refuses the words in an inactive
```ifdef`` branch, and it does not see them when a macro spells them.

With this frontend, ``$past``, ``$rose``, ``$fell``, ``$stable`` and ``$changed`` read a free value
at the first step. The value in the declaration of a variable has no effect on it. An assertion only
gets stricter from this, but a cover statement can be reached at the first step when it should not.
Guard such a property with a register that is 0 at the first step:

.. code-block:: systemverilog

   logic past_valid = 0;
   always_ff @(posedge clk) past_valid <= 1;
   cover property (@(posedge clk) past_valid && $rose(ready));

A checker module has no effect until a ``bind`` places it. If the design has no assertion, the run
fails. If another assertion exists, the run passes, and it warns: ``formal.unreached_property_files``
lists each Verilog or SystemVerilog source that holds an ``assert``, ``assume`` or ``cover`` while no
property of the model comes from it. Such a file holds a checker that no ``bind`` or instance
reaches, so list the file with the ``bind``. The check reads the text without comments and strings,
so a property in an inactive ```ifdef`` branch also warns, and a property that a macro writes is not
seen. It finds nothing for a checker file that ``rtl.sources`` does not list, so also read
``formal.assertions``. The count comes
from the prepared model, so a property that Yosys removes as constant is not in it.

Clocks and depth
----------------

By default, SBY replaces every clock with one implicit step, and it does not check that this is
valid. So the flow inspects a flattened copy of the prepared model and fails the run when the design
does not fit. All state, clocked properties and memory ports must use the rising edge of one bit of
one top-level input, and no logic can read that bit as data. A design with more than one clock, a
falling edge, a derived or gated clock, an asynchronous reset or a latch fails. This holds for a
FAIL of SBY as well, because a counterexample of the wrong model proves nothing. The inspection runs
in the task, so the run fails after SBY ends. SBY gets the prepared model unchanged.

Set ``multiclock`` to true to model every clock edge and asynchronous change (SBY ``multiclock on``).
This changes the meaning of the run:

- ``depth`` counts global sampling steps, and a regular clock needs two for each cycle. So the
  default ``depth`` is 40. A failure that ``depth`` 7 finds by default needs ``depth`` 12. An
  irregular clock has no fixed ratio.
- No clock has to toggle. An assertion that never gets a clock edge holds without a check, so state
  the clock in the harness, and use ``cover`` to show that the clocks run.
- Inputs can change between clock edges, so state their stability in the harness if the design
  relies on it.
- The check of the assumptions after ``prove`` is weak. A stalled clock meets every clocked
  assumption, so that check finds little.

SBY gives a clocked cell the value of its data one step before the clock edge. A simulator gives it
the value at the edge. These differ in two cases, and the flow fails the run for both, because a
PASS could be wrong:

- Logic that reads its own clock as data, directly or through logic. ``q <= clk`` is an example.
- Logic on a clock that state drives, when it reads state on the clock behind that state. If ``d``
  is a flop on ``clk`` and clocks ``q``, then ``q <= e`` reads the new value of a flop ``e`` on
  ``clk`` in a simulator and the old value in SBY. This also holds when a latch or an asynchronous
  reset drives ``d``. A clock divider whose logic reads only its own state is accepted, with a
  shared asynchronous reset as well.

The second check does not compare clock edges. So it also refuses logic on ``d`` that reads a flop
on the falling edge of ``clk``, which SBY reads correctly.

In both models, a clocked property is checked one step after its clock edge, so the last step of
``depth`` checks no clocked property. A failure at cycle 5 needs ``depth`` 7. So a ``depth`` of 1 is
for a combinational design: the run fails if the model has state or a clocked property.

Solvers
-------

Each mode runs one engine. Xeda selects no other solver, and it has no fallback:

- ``bmc`` and ``cover`` run ``smtbmc`` with Bitwuzla. Before the search, the engine checks that the
  assumptions are satisfiable (presat). Contradictory assumptions fail the run. They do not pass.
- ``prove`` runs ``btor rIC3 -e ic3``, the IC3 engine of rIC3 alone. The ``btor`` engine has no
  presat check, so after a proof a second task keeps only the assumptions and checks them with
  ``smtbmc`` and Bitwuzla for 20 steps (40 with ``multiclock``). The run fails if no trace meets
  them. An assumption that excludes every trace only after those steps still passes vacuously, so
  use ``cover`` to show that the proof reaches what matters. A counterexample meets the assumptions
  along its trace, so a failed proof needs no second task. The ``timeout`` applies to each task.

The default portfolio of rIC3 runs several engines and writes ``/tmp/rIC3``, outside the run root.
On the tested tuple, the single IC3 engine avoids both. This is not a ranking of the engines. Xeda
has not measured whether IC3 is faster than the portfolio.

SBY and every program that it starts come from one directory: the directory of the ``sby`` on
``PATH``. The OSS CAD Suite installs all of them in its ``bin`` directory, and its ``sby`` wrapper
puts that directory first on ``PATH``. Before SBY starts, the flow checks that the programs of the
mode are in that directory: ``yosys``, ``yosys-smtbmc`` and ``bitwuzla`` in every mode, and
``rIC3``, ``yosys-witness`` and ``btorsim`` also for ``prove``. The last two turn a counterexample
into a trace. A missing program fails the run with the error code
``executable_not_found``. A program of the same name elsewhere on ``PATH`` does not replace it.

The flow gives SBY the absolute path of each program that SBY has an option for (``--yosys``,
``--smtbmc``, ``--rIC3`` and ``--witness``), so the ``YOSYS``, ``SMTBMC``, ``WITNESS`` and ``RIC3``
environment variables do not apply. SBY has no option for Bitwuzla and ``btorsim``: SBY or
``yosys-smtbmc`` finds them on ``PATH``. The flow puts the directory of ``sby`` first on the
``PATH`` of SBY, and the ``yosys-smtbmc`` wrapper of the OSS CAD Suite puts it first again. Xeda
cannot see what another wrapper does with ``PATH``. SBY puts each path into a shell command without
quotes, so the flow refuses a directory that holds a character other than a letter, a digit or one
of ``_ . + - /``.

Verdicts and evidence
---------------------

The flow always runs. It never reuses a formal result, because SBY starts Yosys and its engine
itself, and Xeda does not trace those programs.

Xeda reads the SBY status, and it checks the status against the exit code. PASS passes the run. FAIL
rejects it: an assertion fails within ``depth`` steps (``bmc``), an assertion fails (``prove``), or a
cover statement is not reached within ``depth`` steps (``cover``). The traces are in the evidence
archive. The run fails for any other status, such as UNKNOWN, TIMEOUT or ERROR, for a status that
does not match the exit code, and for a model with no statement of its mode: no assertion for
``bmc`` and ``prove``, and no cover statement for ``cover``.

The run also fails when the model holds a symbolic value (``anyconst``, ``anyseq``, ``allconst`` or
``allseq``), a liveness or fairness property, or a blackbox in the hierarchy of the top. The
property subset is limited and tested. Do not assume that every SVA or PSL construct is checked.
Mixed-language designs are refused, and no proof cache exists.

Each run keeps the SBY log (``log``), the generated task (``config``), the status file (``status``),
the SBY task log (``task_logfile``) and the evidence archive (``evidence_archive``). The archive,
``sby_evidence.zip``, holds every regular file of the SBY work directory: the task log, the model,
the engine logs and every trace (``.vcd``, ``.yw`` and testbench files). Symbolic links are neither
followed nor archived. Xeda writes the archive when SBY ends by itself, also on an error exit. It
writes none after an interrupt.

The results record SBY, Yosys and the engine program, each with its absolute path and its
version. No version is refused. The tested tuple is SBY 0.70, Yosys 0.70, Bitwuzla 0.9.1 and rIC3
1.5.2, from the OSS CAD Suite of 2026-10-28, on macOS with arm64. The VHDL tests used a GHDL plugin
rebuilt for that Yosys, because the plugin of that suite does not load on macOS with arm64. Linux
is not tested yet. The results also count the assertions, assumptions and cover statements in the
hierarchy of the top.

Open-source FPGA flows: devices and tuning
==========================================

``yosys_fpga`` runs the Yosys synthesis pass of the selected family (``synth_<family>``). It
supports ECP5, iCE40, Nexus, Xilinx and Gowin. ``nextpnr`` adds verified device selection,
constraints and output formats for ECP5 (Trellis ``textcfg``), iCE40 (``asc``), Nexus (``fasm``)
and Xilinx 7-series (``fasm``, with the ``nextpnr-himbaechel`` of openXC7). ``fpga_pack`` packs
ECP5 with ``ecppack``, iCE40 with ``icepack`` and 7-series with ``fpga-as``, and ``openfpgaloader``
programs the bitstream. Each flow rejects a family for which it has no tested mapping or packer,
before any synthesis runs. ``open_xc7`` is a removed flow name: build with ``fpga_pack`` and
program with ``openfpgaloader``.

The options of the Yosys synthesis passes changed between releases, so ``yosys_fpga`` chooses them
by the installed Yosys version. Yosys 0.63 is the minimum, and Xeda checked the options through
0.69. ABC9 is the default mapper everywhere. The pass for Xilinx uses it only with ``-abc9``
before Yosys 0.69, and Xeda passes that option. The other passes use it unless given ``-noabc9``.
Since Yosys 0.69, every pass uses ABC9 and cannot turn it off. ``abc9: false`` maps with classic
ABC, and ``retime`` enables ``-retime``. Yosys 0.69 removed both choices, so with that release
they are errors. On iCE40, ``noabc`` maps LUTs without ABC at all.

``flatten`` left unset on a Xilinx device is ``true``. ``synth_xilinx`` alone keeps the hierarchy.
Flattening measured better in the designs that were tried. As with ``flatten: true``, Xeda flattens before it writes ``rtl_verilog`` and ``rtl_json``,
so those files are flat too. ``flatten: false`` keeps the hierarchy. The Lattice, iCE40 and Gowin
passes flatten on their own, so for them an unset ``flatten`` adds nothing, and the RTL outputs
keep the hierarchy. Under ``synth_pass_only``, an unset ``flatten`` is the choice of the pass for
every family. A setting for which the selected pass has no option is an error and is not ignored.
``nowidelut`` disables the wide LUT implementations that use hard MUX resources. Left unset, it is
on for ECP5 in the full recipe and off everywhere else. ABC9 counts a wide ECP5 LUT as one LUT, but
it costs several LUT4s and hard MUXes. In a benchmark of 23 ECP5 designs, ``nowidelut`` saved 11%
of the LUTs on average at the same average fmax, and single designs got faster or slower by up to
17%. ``nowidelut: false`` leaves the mapping choices to the synthesis pass, as an unset
``nowidelut`` does under ``synth_pass_only``. iCE40 UltraPlus DSP
and SPRAM inference are available as the ``ice40_dsp`` and ``ice40_spram`` settings of
``yosys_fpga``.

``out_of_context: true`` synthesizes the design as a block that a larger design instantiates. The
netlist has no IO buffers and no clock buffer that the synthesis inserted. Xilinx gets
``-noiopad -noclkbuf``, Gowin gets ``-noiopads``, and Nexus gets ``-noiopad``. The ECP5 and iCE40
passes insert no such buffers, so the setting changes nothing there. ``synth_flags`` must not
repeat these flags, and for Lattice it must not give ``-iopad``. Xeda refuses either one before
anything runs. Use the setting for utilization estimates and block netlists. A Nexus netlist
without IO buffers is no input for ``nextpnr``, which refuses it. ``out_of_context`` is a shared
setting, so ``yosys_fpga`` and ``nextpnr`` in one chain must agree on it before anything runs, and
``nextpnr`` takes it for ECP5 only. ``vivado_impl`` declares no ``out_of_context``. It implements
a Xilinx netlist without IO buffers, and Vivado inserts the IO buffers itself. The Xilinx pass stops with an
error on a top module that has tri-state buffers.

``yosys_fpga`` removes the formal cells (``$check``, ``$assert``, ``$assume`` and ``$cover``) and
the ``$print`` cells that an immediate ``assert`` or a ``$display`` makes, after it writes the RTL
outputs and before synthesis. No FPGA tool reads them, so the netlists, the utilization report and
the timing report do not hold them. ``synth_pass_only`` adds no step to the pass, so it keeps them.
``yosys`` keeps them as well. The ``sta`` and ``ltp`` analyses run on a copy of the design and
never change a netlist.

``stop_after: rtl`` (``yosys`` has it too) elaborates the design, writes the RTL outputs
(``rtl_json``, ``rtl_verilog`` and ``rtl_graph``) and stops before synthesis. The run succeeds,
with no netlist and no report. Xeda refuses, before anything runs, a setting that asks for what
synthesis writes: ``netlist_json`` and ``netlist_verilog`` (both on by default), ``netlist_graph``,
``write_blif``, ``sta`` and ``ltp``. So write ``-s yosys_fpga.stop_after=rtl yosys_fpga.netlist_json= yosys_fpga.netlist_verilog=``.
A flow that takes the netlist, such as ``nextpnr``, cannot follow a stopped flow. Xeda refuses the
plan, and the message names that flow.

A Lattice ordering code as ``fpga.part`` selects the Yosys timing model and the nextpnr device and
package. Examples are ``iCE40UP5K-SG48I`` and ``iCE40HX8K-CT256`` (temperature grades and
tape-and-reel suffixes are accepted), and ``LFE5U-85F-8BG381C``. For Nexus, give the full device
name that nextpnr-nexus uses, such as ``LIFCL-40-9BG400C`` (``nextpnr-nexus --list-devices``).

``nextpnr`` uses the timing-driven placer and router that each backend has as its default. Specify
the actual part, package, speed grade and timing constraints before you compare results.
``clock.period`` sets the frequency constraint.

Put pin files in ``rtl.sources`` with the types ``Lpf`` (ECP5), ``Pcf`` (iCE40), ``Pdc`` (Nexus) or
``Xdc`` (Xilinx). Xeda concatenates the files of the selected family in source order. When there
are none, it uses the pin file of the selected board. Xeda concatenates typed ``Sdc`` sources
separately, appends the file of the optional ``sdc`` setting, and passes the result once through
``--sdc``. A clock may have only one timing constraint across pin files, SDC files and flow
settings. An error for a duplicate names both original paths and lines, or the clock setting and
its period. A clock that only a file constrains gets its timing from the file, with no generated
frequency. Xeda refuses the removed ``lpf_cfg``, ``pcf_cfg`` and ``pdc_cfg`` settings. The error
names the typed pin file to list in ``rtl.sources`` instead
(``{file: "pins.lpf", type: Lpf}``).

The ``sdc`` setting, the hooks and ``py_script`` name files relative to the design root (or with
``$DESIGN_ROOT``). A setting of another architecture is an error. A fixed ``seed`` makes
comparisons reproducible. Try several fixed seeds when you optimize a particular design. The common
settings ``placer``, ``router``, the HeAP weights and the hooks allow measured experiments. The
experimental settings ``tmg_ripup``, ``parallel_refine`` and (for iCE40) ``opt_timing`` stay
opt-in. A faster or smaller Yosys netlist alone does not show an improvement in routed Fmax.

For example, list ``{file: "pins.pcf", type: Pcf}`` in ``rtl.sources``, then run::

    xeda run nextpnr blinky.yaml -s nextpnr.fpga.part=iCE40HX1K-TQ144 \
      -s nextpnr.clock.period=20ns -s nextpnr.seed=2
    xeda run openfpgaloader blinky.yaml -s openfpgaloader.write_flash=true -s openfpgaloader.verify=true

Use ``xeda list-settings <flow> --json`` with ``yosys_fpga``, ``nextpnr``, ``fpga_pack`` or
``openfpgaloader`` to inspect all named settings. ``synth_flags``, ``extra_args`` and the
``packer_args`` of ``fpga_pack`` expose switches that depend on the device family or the tool
version and have no setting of their own. The installed tool must support those switches.
Placement and programming are different operations: ``openfpgaloader`` is the only flow here that
writes hardware.

Running only the Yosys synthesis pass
-------------------------------------

By default, ``yosys_fpga`` adds the preparation and cleanup stages of Xeda around
``synth_<family>``. ``synth_pass_only: true`` omits those stages and reads the sources of the
design as a bare ``yosys <files>`` does: a Verilog source with plain ``read_verilog`` and a
SystemVerilog source with ``read_verilog -sv``. The reader follows the ``type`` of each source,
which its suffix gives unless the design states another type. So a ``.v`` file typed
``SystemVerilog`` (or a ``.sv`` file typed ``Verilog``) is read as that type, and not by its suffix
as Yosys would read it. The parameters of the design, ``synth_flags`` and an explicitly selected
ABC9 script still apply in either mode. In pass-only mode, Xeda refuses the settings that request
extra Xeda stages, or that make the mode read differently from ``yosys <files>``. It does not
ignore them silently:

``prep``, ``pre_synth_opt``, ``post_synth_opt``, ``splitnets``, ``post_synth_rename``,
``black_box``, ``keep_hierarchy``, ``set_attribute``, ``set_mod_attribute``, ``clockgate_map``,
``rmports``, ``stop_after``, ``rtl_json``, ``rtl_verilog``, ``rtl_graph``, ``sta``, ``ltp``, a
nonempty ``read_verilog_flags``, a ``systemverilog`` front end other than ``default`` and a
nonempty ``read_systemverilog_flags``.

Three of these are reader choices of Xeda, which the full recipe keeps. The mode needs their native
values written out: ``read_verilog_flags: []``, ``systemverilog: default`` and no
``read_systemverilog_flags``. ``read_verilog_flags`` defaults to ``-sv``, which Yosys does not pass
for a ``.v`` file. The option changes what such a file accepts: ``logic`` is a keyword with
``-sv`` and an identifier without it. ``systemverilog`` defaults to ``slang``, a plugin whose
``read_slang`` is not what ``yosys file.sv`` runs. ``default`` is the built-in ``read_verilog -sv``
of Yosys, which reads a ``.sv`` source. Xeda refuses these three settings by value, so it refuses
their defaults too. On the command line, the empty list is ``-s yosys_fpga.read_verilog_flags=`` (an empty
value). The text ``[]`` is refused, as it is for every list setting.

The default ABC9 behavior depends on the mode. In the full recipe of Xeda, an unset ABC9 script
selects ``flow3``. In pass-only mode, an unset script leaves the choice to the Yosys synthesis pass.
Neither mode gives ABC9 a delay target unless ``abc9_delay_target`` sets one (described below), and
the clock never sets it. ``abc9_script`` can choose one of the scripts that Yosys includes, in
either mode: ``default``, ``default.area``, ``default.fast``, ``flow``, ``flow2``, ``flow3`` or
``flow3mfs``. The script names come from the installed Yosys build. The script selection matters
only when ABC9 mapping is enabled. ``flow3`` maps several times and keeps the best result. In a
benchmark of 65 designs on ECP5, iCE40 and Xilinx 7-series, it gave a clearly higher fmax than
``default`` on 18 designs and a clearly lower one on none, for about 1.4 times the run time of
Yosys. ``flow`` and ``flow2`` took longer and were not faster than ``flow3``.

.. code-block:: bash

    xeda run yosys_fpga blinky.yaml -s yosys_fpga.synth_pass_only=true yosys_fpga.read_verilog_flags= \
      yosys_fpga.systemverilog=default
    xeda run yosys_fpga blinky.yaml -s yosys_fpga.synth_pass_only=true yosys_fpga.read_verilog_flags= \
      yosys_fpga.systemverilog=default yosys_fpga.abc9_script=flow2
    xeda run fpga_pack blinky.yaml -s yosys_fpga.synth_pass_only=true \
      yosys_fpga.read_verilog_flags= yosys_fpga.systemverilog=default

``abc9_delay_target`` is a time, such as ``2.5 ns``, and it applies in either mode. Yosys gives it
to ABC9 in picoseconds as the required time of the LUT mapping (the ``-D`` option of the ``&if``
command of ABC). The Yosys log shows it, for example ``ABC: + &if -W 300 -D 2500``. ABC9 can use a
required time only when the mapped logic can meet it. If the required time is lower than the least
delay that ABC9 can reach, ABC9 maps for that least delay, as it does with no required time, and the
netlist does not change. ABC then prints ``ABC: Warning: Cannot meet the target required times
(2500.00). Mapping continues anyway.`` in the Yosys log. If the required time is higher, ABC9 spends
the slack on area. The mapping can change, and it can get smaller. It can also keep its LUT count
and change only the mix of LUT sizes. So the netlist changes with the target only when the target is
slow for the design. A design with little logic to trade can map to the same netlist at every
target.

The delay of ABC9 is that of its LUT model, without routing. It is much shorter than the clock
period that the routed design meets, so a target taken from the period is slow for almost every
design. On ECP5, a target of two thirds of the period made ABC9 spend that slack on area, and it
cost about 13 percent fmax in the geometric mean of seven designs. Xeda therefore does not take
the target from the clock. Set ``abc9_delay_target`` only to trade fmax for area on purpose, and
compare the routed results.

Pass-only mode does not by itself guarantee the same result as a native Yosys command. To compare
them, match the Yosys version and the FPGA family, the source paths and their order, the
parameters, the flags of the synthesis pass and the ABC9 script. The mode itself matches the
reader. For plain Verilog and for SystemVerilog that the built-in front end of Yosys reads, the
mode reproduces the native netlist cell for cell and name for name (checked against the installed
Yosys). Yosys also embeds source paths in generated names, so use the same path spellings on both
sides.

The synthesis pass of the family reads its own primitive libraries. If ``verilog_lib`` also names
one of those files, Xeda skips that duplicate read. It compares the file itself (including paths
through links) with the data directory of the installed Yosys. Every ``read_verilog`` advances the
shared counter of generated names in Yosys, and ABC9 maps by generated names, so an extra library
read can change the netlist. Xeda gets the data directory from ``yosys-config`` beside the selected
Yosys executable (or in the selected container image). A difference in cell counts alone does not
show a difference in quality.

Xilinx 7-series with openXC7
----------------------------

Artix-7, Kintex-7, Spartan-7, Virtex-7 and Zynq-7000 parts build with the openXC7 1.0 toolchain:
its ``yosys``, its ``nextpnr-himbaechel`` (the Xilinx backend) and ``fpga-as``. Put its ``bin``
directory on ``PATH``. Xeda finds the tool data from the resolved ``nextpnr-himbaechel``
executable, in ``<prefix>/share/nextpnr/himbaechel`` and ``<prefix>/share/nextpnr/prjxray-db``, and
reads no environment variable of the ``CHIPDB_DIR`` kind. This is a design for the Arty A7-100T:

.. code-block:: yaml

    name: blinky
    rtl:
      sources:
        - "blinky.v"
        - "blinky.xdc"   # pins: an Xdc source, typed by its suffix
      top: blinky
      clock.port: clk
    flows:
      yosys_fpga:
        fpga.part: xc7a100tcsg324-1
      nextpnr:
        clock.freq: 100 MHz

``xeda run fpga_pack blinky.yaml`` synthesizes, places and routes the design, and packs
``outputs/blinky.bit`` in the run directory of ``fpga_pack``. Nothing is programmed. ``xeda run
openfpgaloader blinky.yaml`` builds the same bitstream if it is not up to date, and loads it. You
give the part once, because ``fpga`` is shared along the declared edges.

.. warning::

   Some builds of the openXC7 ``nextpnr-himbaechel`` write wrong bits and print no error. The build
   succeeds, the timing is met, and the bitstream can behave differently from the design. The
   openXC7 1.0 release and ``1.0.0-41-g3e5c2cdd`` (2026-10-05), the commit that the installer of
   the openXC7 toolchain pinned, have none of the fixes below. At least these defects are known.
   Each item says what the design contains and what goes wrong:

   * A multiplication that Yosys maps to a ``DSP48E1``: the DSP ignores its A operand (issue 39,
     pull request 66).
   * A memory with initial contents that Yosys maps to ``RAM32M`` or ``RAM64M``: every LUT of the
     memory is 0 (pull request 70).
   * A shift register on the falling clock edge: it shifts on the rising edge (pull request 70).
   * A block RAM with an initial value or a reset value on its output register: the register
     starts at 0, and a reset loads 0. A simple dual-port memory that is 64 bits wide, in one
     ``RAMB36E1``, gets the wrong write width (pull request 69).
   * An ``ODDR`` that drives the T input of an ``OBUFT`` or ``IOBUF``: the tri-state is not
     registered. An ``ODDR`` with no ``INIT`` starts high instead of low (pull request 72).
   * An ``MMCME2`` or ``PLLE2``: the loop filter, power and fractional-divide registers, the duty
     cycle and a negative phase differ from Vivado's (pull request 68).
   * The differential and drive settings of a pad: a ``TMDS_33`` input is programmed as
     ``LVDS_25``, an ``LVDS_25`` or ``TMDS_33`` output on a high-range bank gets a bit that
     Vivado does not set, ``LVCMOS33`` with ``DRIVE 16`` gets 12 mA, and the internal stages of an
     ``IDDR`` start with the wrong values (pull request 71).
   * A memory of 64K words by 1 bit or deeper, which Yosys maps to cascaded ``RAMB36E1`` pairs:
     the router usually fails, and a pair that does route has the wrong address bit and is not
     marked as the lower block (pull request 67).
   * An output of a high-performance bank that an ``ODDR`` or an ``OSERDESE2`` drives: the pad is
     driven around the register (pull request 78).

   The chain ``yosys_fpga+nextpnr+fpga_pack`` is affected. A timing report or a utilization report
   cannot show these defects. Only a test of the bitstream itself can. Use a build of the ``main``
   branch of openXC7/nextpnr at commit ``26f5e17a5`` (``1.0.0-75-g26f5e17a``) or later. That
   commit has every fix in this list. ``nextpnr-himbaechel --version`` names the build. Xeda does
   not check the build. The authors of the fixes compared the bitstreams with Vivado's for the same
   netlist. None of the pull requests reports a test on a board.

``fpga.part`` must be the full ordering part (device, package, pin count and speed grade, for
example ``xc7a100tcsg324-1``) as the Project X-Ray database lists it. Xeda refuses a bare device
name before synthesis. ``board: arty_a7_100t`` or ``arty_a7_35t`` fills it in (``xeda
list-boards``). So do ``basys_3`` (``xc7a35tcpg236-1``) and ``stlv7325_v2`` (``xc7k325tffg676-2``).

Constraints
~~~~~~~~~~~

``Xdc`` sources carry the pins (``set_property`` with ``PACKAGE_PIN`` or ``LOC``, and
``IOSTANDARD``) and may carry ``create_clock``. With no ``Xdc`` source and a ``board``, Xeda uses
the bundled pin file of the board. The bundled Arty files are active, pin-only derivatives of the
master XDC of Digilent, and they keep its port names (``CLK100MHZ``, ``led[0]``, ``sw[0]``,
``btn[0]`` and so on). A design that relies on the fallback names the ports of its top module that
way. The ULX3S file likewise uses the names of the board (``clk_25mhz``, ``led[0]`` and so on), and
it sets a 25 MHz constraint on ``clk_25mhz``. The bundled Xilinx files contain no clock constraint.
Timing comes from the ``clocks`` setting of the flow, or from the files of the design,
and each clock has one authority. With no clock constraint at all, nextpnr analyzes at its default
of 12 MHz, and Xeda says so. nextpnr reads ``set_property PULLTYPE PULLUP [get_ports rst]``. It
ignores ``set_property PULLUP true [get_ports rst]`` and prints no warning, so a port that uses the
second form gets no pull-up. The bundled pin files use neither form, and a pin file of your own may.

The bundled ``basys_3`` and ``stlv7325_v2`` files constrain the clock, every user LED, the user
buttons and the USB-UART, and nothing else. A design that relies on them names its ports as
follows. Each file gives the source of every group of pins. The ``stlv7325_v2`` pins are checked on
hardware, as described below. The ``basys_3`` pins are not.

* ``basys_3`` uses the names of Digilent, all LVCMOS33: ``clk``, ``led[15:0]``, the buttons
  ``btnC``, ``btnU``, ``btnL``, ``btnR`` and ``btnD``, and the UART's ``RsRx`` (an input of the
  FPGA) and ``RsTx`` (an output). The LEDs and buttons are active high, and ``btnC`` is the reset
  button.
* ``stlv7325_v2`` has no vendor names. Its ports are ``clk_p`` and ``clk_n`` (the differential
  clock, DIFF_SSTL15: the design needs an ``IBUFDS`` and a ``BUFG``), ``led[7:0]`` (LED0 to LED7),
  ``btn[1:0]`` (``btn[0]`` is K2, ``btn[1]`` is K3), and the UART's ``uart_rx`` (an input) and
  ``uart_tx`` (an output). The LEDs and buttons are active low. The jumper J4 sets the voltage of
  the bank of ``btn[1]`` and the UART. Their standard, LVCMOS33, is right with J4 at 3.3 V. The file
  is for the second (2023) revision of the board. The Vivado board files on GitHub (rriggs) describe
  the first revision, which has other UART pins and a 100 MHz clock on F17 (the second has a 50 MHz
  clock on F17, as listed in the `STLV7325 v2 platform source
  <https://github.com/litex-hub/litex-boards/blob/10debf146d433ce8ac8aedcac84e97d252ff4d5b/litex_boards/platforms/sitlinv_stlv7325_v2.py#L19-L25>`_).
  This target uses the separate 200 MHz differential input described below.

  The clock, LED, button and UART pins are checked on one board. A counter behind an ``IBUFDS`` and
  a ``BUFG`` on the clock pins ran at 200 MHz, read over JTAG. A static pattern and a walk lit LED0
  to LED7 in order, and holding K2 or K3 lit ``led[0]`` or ``led[1]``. Text sent on ``uart_tx``
  arrived through the board's USB-UART bridge (a WCH CH9102), and an echo design on ``uart_rx`` and
  ``uart_tx`` answered at 115200 and 3 Mbaud. The FT4232H that programs the board is not that UART.
  A plain echo test can pass through a wire loopback without testing the FPGA: a loopback plug, a
  wrong port, or a programmer that ties TXD to RXD on a spare channel. Build with
  ``ECHO_TRANSFORM=1`` and run with ``--transform`` to check that the FPGA is in the data path.
  The four LEDs beside the SFP cages (LED8 to LED11) are not ports: they follow
  ``led[2]``, ``led[3]``, ``led[1]`` and ``led[0]`` through a level shifter.

The chip database
~~~~~~~~~~~~~~~~~

nextpnr needs a database for the die, which openXC7 generates from the Project X-Ray data. Xeda
generates it on first use and keeps it under the run root, in
``.cache/xilinx-chipdb/<identity>/<die>.bin``. Every design that uses that run root shares it. The
first build of a die runs a generator that takes noticeable time and memory, and larger dies need
more. Later launches start no generator. Xeda identifies an entry by content: the nextpnr and
``bbasm`` executables, the generator and the files of the database family. Another installation, or
an updated one, therefore gets its own entry. Xeda never modifies an entry, and ``xeda scrub`` and
``--clean`` leave the entries alone. Delete the ``.cache`` directory to reclaim the space.
``chipdb`` names an existing database file to use instead, and then Xeda generates nothing.
``prjxray_db`` names another Project X-Ray database root, and ``nextpnr`` and ``fpga_pack`` must
agree on it. Generation and the Python hooks of nextpnr run with bytecode writing off, so Xeda
never writes to the installation.

Tuning
~~~~~~

``delay_matrix`` (``build``, the default of the backend, or ``off``), ``hold_fix`` (``true``, or a
pass limit) and ``hold_detour_max`` are options of the Xilinx backend itself. ``seed``, ``placer``,
``router`` and the hooks are common to every nextpnr backend. ``placement`` names a location that
Xeda delivers the placement dump to.

Result keys
~~~~~~~~~~~

``ff`` counts ``SLICE_FFX`` cells, ``bram`` counts ``RAMB18E1`` plus ``RAMB36E1``, ``dsp`` counts
``DSP48E1`` and ``io`` counts pads. ``bel_types`` holds the number of bels used of each type,
by the bel name that nextpnr gives (``CARRY4``, ``SLICE_LUTX``). ``device`` is the part, and
``fabric`` is the die that was routed. Every ``available`` total in the utilization describes the
fabric, so an ``xc7a35t`` (routed as an ``xc7a50t``) shows
the totals of the larger die. ``clock_port`` is given only when the one reported clock domain is
itself a port of the top module. A domain that is named for the output net of a buffer or a clock
generator keeps its raw name alone. A run that misses its timing constraint fails with the
"Max frequency ... (FAIL at ...)" line that nextpnr prints, unless ``timing_allow_fail`` is set.

``lut`` is reported per toolchain and per stage, and ``lut_basis.stage`` and
``lut_basis.method`` say which. After ``nextpnr`` it is the number of distinct LUT locations (tile,
site and one of A-D) that the placement occupies. A location whose two outputs are both used counts
once, and LUTs used as distributed RAM or shift registers are included. ``yosys_fpga`` estimates it
from the mapped primitives (``lut_use.logic``, ``lut_use.ram``, ``lut_use.srl``) before packing.
The estimate counts the LUTs that each primitive takes, not the cells. ``LUT1`` to ``LUT6``,
``CFGLUT5`` and ``INV`` count one each, and ``LUT6_2`` counts two. A shift register counts one. A
distributed RAM or ROM counts the LUTs that its bits need, for example four for ``RAM64M``. So
``lut`` is not the sum of the ``LUT1`` to ``LUT6`` entries of ``cell_types``, which holds the
number of cells of each type. Vivado can merge an ``INV`` into the LUT or the invertible pin that it
drives, so for a design with many ``INV`` cells the estimate is high.

The count of ``nextpnr`` and the estimate of ``yosys_fpga`` differ for one design, and neither is certified comparable with the utilization
report of Vivado. Compare a design against itself across settings or seeds with one toolchain, and
not across toolchains. The same holds for ``fmax``: the timing model of nextpnr is not the model of
Vivado (see :ref:`flow-results`).

Packing and programming
~~~~~~~~~~~~~~~~~~~~~~~

``fpga_pack`` runs ``fpga-as`` with the Project X-Ray family database and the part. It writes into
a scratch file in its run directory, and it publishes the bitstream only when the packer succeeded
with a nonempty file, so a failed run leaves no partial bitstream. A Project X-Ray database often
has the part data of one speed grade only. A device and package are one die with one pinout, so the
speed-grade directories of one device and package are expected to agree. ``fpga_pack`` uses the
directory of the exact part when the database has one. If not, it uses the directory of the same
device and package at the lowest other speed grade (the smallest grade number; a plain grade comes
before its ``L`` variant), and it logs which part it asked for and which directory it used. It
warns if the ``part.json`` or ``package_pins.csv`` of the other grades differ from the one it uses.
``nextpnr`` keeps the exact grade for timing. The header of the bitstream, which ``fpga-as``
writes, names the part whose data was used. A build for ``xc7k325tffg676-2`` that is packed with
the ``-1`` data says ``xc7k325tffg676-1``. ``fpga_pack`` never uses another device or package. If
the database has no directory for the device and package at any speed grade, the flow fails before
any tool runs. The message names the part, the directory it searched, and the packages of the same
device that the database has, with their speed grades.

``openfpgaloader`` loads into SRAM by default. ``write_flash`` programs the flash, and ``verify`` is
accepted only with it. A ``cable`` takes precedence over the board. With a ``cable``, the flow
passes ``--cable``, and ``--fpga-part`` when the part is known. It passes no board name, even when
``board`` is set. Without a ``cable``, when ``board`` is set, the flow passes the
``openfpgaloader_board`` of the board to openFPGALoader as ``--board``, and no ``--fpga-part``.
openFPGALoader knows the part of the board, and the option would replace it. A board that
openFPGALoader does not know has no ``openfpgaloader_board``. Then the flow gives the part of the
board as ``--fpga-part``. openFPGALoader uses ``--fpga-part`` as written to name the bridge
bitstream that it needs to write a flash (``spiOverJtag_<device><package>.bit.gz``), which has no
speed grade. So the flow gives a Xilinx part without its speed grade (``xc7a35tcpg236``), and any
other part as it is. Every bundled board has an ``openfpgaloader_board``, taken from the board list
of openFPGALoader itself (``basys_3`` is ``basys3``, ``ulx3s_85f`` is ``ulx3s``). When no part is
known, from ``fpga`` or from the board, the flow gives no ``--fpga-part``, and openFPGALoader
detects the device. Programming the flash needs the device, so Xeda refuses ``write_flash`` before
anything runs when neither ``fpga`` nor a board gives it. What the loader printed is in
``openfpgaloader.log`` in the run directory of the flow. In a terminal, Xeda runs the loader with a
terminal of its own, as you would run it by hand: the colors work, and the progress bar is redrawn
in place. The log has the same text without the escape codes, with one line for each redraw. Without
a terminal (a pipe, a file, a CI log), or with colors switched off (the ``NO_COLOR`` environment
variable), the loader writes a line for each update of the bar.

openFPGALoader opens the first probe whose USB id fits the cable (``digilent`` is
``0x0403:0x6010``). It does this before it reads the ID code of any FPGA, and ``--fpga-part`` does
not change it. With two boards of one kind connected, for example an Arty A7-100T and a Basys 3, it
can program the wrong one. So the flow chooses the probe when the run names none. It does this when
all of these hold:

* The run names no probe: no ``usb_serial_num``, no ``cable_index``, and none of ``--ftdi-serial``,
  ``--usb-serial-num``, ``--cable-index``, ``--busdev-num``, ``--vid``, ``--pid``, ``--device`` or
  ``-d`` in ``extra_args``.
* ``extra_args`` gives no other cable or board (``-c``, ``--cable``, ``-b``, ``--board``). When it
  does, probe selection is left to openFPGALoader.
* The cable is known: the ``cable`` setting, else the cable that ``openFPGALoader --list-boards``
  gives the board. A board whose cable is ``Undefined``, or that the loader does not list, has none.
* The part is known: ``fpga.part``, which ``board`` fills in.

The flow asks the loader for the cables, the boards (when the cable comes from the board) and the
probes with the USB id of the cable (``--list-cables``, ``--scan-usb``). With none or one probe,
there is no choice to make. With two or more, it reads the FPGA of each probe with ``openFPGALoader
--board <board> --ftdi-serial <serial> --detect``. When the ``cable`` setting gives the cable, it
passes ``--cable <cable>`` instead of ``--board``. A board gives the loader its pins and clock,
which a bit-bang cable such as the ULX3S one (``ft231X`` or ``ft232RL``) needs. Probe selection
skips a bit-bang cable given directly with ``cable``; a board-supplied cable has pin assignments
that Xeda can use.

``--detect`` reads the JTAG ID code. It does not configure or reset the FPGA, but it resets the
JTAG state machine, sets the lines of the FTDI chip, and opens every probe with that USB id,
whether it is a programmer or not. For example, the cable of the ``stlv7325_v2`` board is
``ft4232`` (``0x0403:0x6011``), the id of the FT4232H in a Xilinx debugger, so Xeda opens a
connected debugger too. ``usb_serial_num`` names the probe and skips all of this.

A detected model matches the part when both, in lower case and without punctuation, start alike
and the part does not continue with a digit: ``xc7a35`` matches ``xc7a35tcpg236-1``, not
``xc7a350t``. With ``index_chain``, the device at that index of the chain is the one that counts.
Without it, any FPGA of the chain counts. The matching knows the model names of Xilinx 7 series,
UltraScale and UltraScale+, Lattice ECP5, MachXO2 and Nexus, Gowin (by series and capacity), and the
Intel MAX II, MAX 10, Cyclone II to V, and Agilex 3 and 5 families.

The flow programs a probe only when exactly one probe matches and every other probe was read and
shows another device. It then adds ``--ftdi-serial <serial>`` to the command line and logs the
probe it chose and the devices on the others. Every supported loader has ``--ftdi-serial``. Release
1.2.0 prefers ``--usb-serial-num`` and keeps ``--ftdi-serial`` as a deprecated spelling. The
``usb_serial_num`` setting passes ``--ftdi-serial`` too.

A probe whose device cannot be read (it is busy, a permission is missing, or the cable prints no
device) is unknown, not excluded. It may be a second board with the same FPGA, and the part cannot
tell two such boards apart. So the run fails before it programs anything when no probe matches,
when several match, and when one matches beside an unknown probe. The message lists every probe
with its serial number, its bus and device number, the device that was detected or why it could not
be read, and the ``usb_serial_num`` setting that names it. ``cable_index`` also works.

When two or more probes fit the cable, the flow does not choose and warns in these cases.
openFPGALoader then opens the first probe that fits:

* No part is known.
* Xeda cannot match the part to the loader's model names reliably: iCE40 (it has no JTAG ID code),
  Spartan-6, MachXO3, Arria 10 and others.
* The cable is a bit-bang cable given with ``cable`` (``ft231X``, ``ft232RL``). Its pins come only
  from a board.
* The probes are not FTDI chips. A USB-Blaster, CMSIS-DAP or J-Link cable opens the first device
  of its id.
* A probe has no serial number, or shares it with another.
* The scan prints no table that Xeda can read, or says that it could not open a probe of that id
  (for example a missing permission).

Xeda names a probe only by the serial number of an FTDI chip. It does not use ``--busdev-num``,
which the loader honors for an FTDI probe only when it was built with libftdi 1.4 or newer, and Xeda
cannot detect the build. In these cases, name the probe with ``cable_index``, or with
``usb_serial_num`` when its serial number is unique. To list the serial numbers, run
``openFPGALoader --scan-usb``.

The queries run in a real run only, never in a plan or ``--dry-run``. They run outside the run
directory, so they write nothing there, and their output is not in ``openfpgaloader.log``. Each has
a time limit. If Xeda cannot get the cable or probe list, openFPGALoader chooses the probe.
If Xeda cannot read a probe with ``--detect``, the flow stops before programming.

Xeda needs openFPGALoader 0.13.1 or newer. It asks the loader for its version (``-V``) before any
flow of the chain runs, so an older loader fails the launch at once, before Xeda builds anything.
The error has the version that Xeda found and the version it needs. The loader prints the DONE
state of a Xilinx FPGA only since release 0.13.0, so with an older loader, a load that left DONE
low would pass. Release 0.13.0 prints its version as 0.12.1, so Xeda cannot tell it from the older
releases and refuses it too.

The run fails when the loader exits with a nonzero status. It also fails when the log shows that
the device was not programmed, because openFPGALoader 1.1.1 exits with status 0 after several
failures. The error of the run (``reported_failure``) says what happened and quotes the lines of the
log that show it. Xeda looks for these signs:

* DONE stayed low after a load into a Xilinx FPGA. The loader prints a line such as ``ir: 1
  isc_done 0 isc_ena 0 init 1 done 0`` and then the status register of the FPGA. If the register
  reports an ID error, the bitstream is for another device than the one on the cable, so check the
  board. The loader uses the first cable that matches. With several boards of one kind connected,
  the flow chooses the probe whose FPGA matches the part (see above). It does not choose when the
  part is unknown or Xeda cannot match it, when the run names a probe (``cable_index``,
  ``usb_serial_num`` or ``extra_args``), or when the probes cannot be told apart. Then the loader
  can program the wrong board. The error tells whether Xeda chose the probe, and which settings
  name one.
  If the register reports a CRC error, the bitstream is damaged or incomplete.
* A step that printed ``FAIL`` or ``Fail``, such as a bitstream file that the loader cannot parse.
* An error message that the loader prints before it ends with status 0. A flash write that fails
  does this: the loader prints why and exits with status 0. Xeda knows the lines that start with
  ``Error:``, ``Can't program``, ``FAIL:`` or ``Verification failed at``, and lines that end with,
  for example, ``Read ID failed``, ``Failed to read flash``, ``flash overflow``, ``disable
  protection failed``, ``wait: Error`` or ``write en: Error``. They show that the flash does not
  answer, is write-protected, is too small, does not accept the data, or holds other data than the
  file.
* A flash write for which the loader knows no part. The loader names the bridge that writes a flash
  after the part of the FPGA. With ``--board``, it takes the part from its own list of boards, and
  that list gives some boards no part (``kc705`` is one). The loader then prints ``Can't program
  SPI flash: missing device-package information``, writes nothing and exits with status 0. Set
  ``cable`` as well (``digilent`` for ``kc705``; ``openFPGALoader --list-boards`` shows the cable
  of each board, and ``Undefined`` where the part is missing). The flow then gives the loader the
  part from ``fpga`` (``--fpga-part``) in place of the name of the board.

A flash write on a Xilinx FPGA must also say that it finished, and Xeda fails the run when it does
not. The loader can stop before it writes without any message, and exit with status 0. A flash of
the SST26VF family that stays locked after the loader unlocked it does this. The flash then holds
its old data, or only part of the file when a write stopped half way. A write that finished ends
with a progress bar and the word ``Done``:

.. code-block:: text

   Writing: [==================================================] 100.00%
   Done

With ``verbose_level: -1`` (or ``--quiet`` in ``extra_args``) the loader prints ``Writing: Done``
instead. Xeda looks for these lines once for each flash chip it writes (twice with
``target_flash: both``). It checked the source of the loader from 0.13.1 to 1.1.1 for them. A later
release that prints another bar fails every Xilinx flash write. The error names the line that this
run needs, how many finished writes it needs and how many the log shows, and what the log holds
after the last one, so read the log. ``verify: true`` makes the loader read the flash back after a
write that finished, and it prints ``Verification failed at`` and an address if the flash holds
other data than the file. The loader does not read the flash back when the write stopped, so the
lines above are the only check for that.

Xeda requires no other sign of success, because the other families and versions print other words
or nothing. A load that fails in another way, with status 0 and none of these signs, passes, so
read the log. A run without a log of its own fails, because it leaves no evidence that the device
was programmed. A Lattice load needs no sign in the log, because the loader exits with a nonzero
status when it fails. An SRAM load needs none either.

Xeda does not notice an in-place change of the installed Project X-Ray database alone, with
``fpga-as`` itself unchanged, when it packs a prebuilt ``Fasm`` source. The files that a tool reads
from its own installation are not inputs, and ``--rebuild-all`` runs everything. It does not notice
a new directory for the exact part either. A ``prjxray_db`` that you set is a setting that names a
directory, and Xeda tracks it as it tracks any such setting.

There is no ``open_xc7`` flow. Running it, or keeping a ``flows.open_xc7`` section in a design
file or project file, fails with "``open_xc7`` was removed: use fpga_pack to build,
openfpgaloader to program". Put the ``nextpnr`` settings in ``flows.nextpnr``, the synthesis
settings in ``flows.yosys_fpga``, and the pin files in ``rtl.sources``. The ``openfpgaloader``
flow refuses the ``nextpnr``, ``packer_args`` and ``bitstream_file`` settings in the same way: use
the ``nextpnr`` and ``fpga_pack`` sections, and a ``Bitstream`` source for a prebuilt file.
``xeda scrub open_xc7 <design>`` removes the run directories that an ``open_xc7`` flow left.

.. _vivado-impl:

Vivado place and route of a yosys netlist
-----------------------------------------

``vivado_impl`` implements a netlist in Vivado, in non-project mode. It reads the constraints and
an EDIF netlist, links the design for the part, and runs the implementation steps of
``vivado_alt_synth``. With the default strategy these are ``opt_design``, ``place_design``, a second
``opt_design``, ``phys_opt_design`` (twice) and ``route_design``. It does no synthesis. Its
``netlist`` input is an ``Edif`` design source or, by default, the EDIF netlist that ``yosys_fpga``
writes for a Xilinx device. So Vivado can place and route the open-source synthesis, and you can
compare it with ``vivado_synth`` and ``vivado_alt_synth`` on one design. The design needs
``rtl.top``, a Xilinx part, a clock, and pin constraints as ``Xdc`` sources (or ``xdc_files``):

.. code-block:: yaml

    # vivado_demo.yaml
    name: blinky
    rtl:
      sources:
        - "blinky.v"
        - "blinky.xdc"   # pins: an Xdc source, typed by its suffix
      top: blinky
      clock.port: clk
    flows:
      vivado_impl:
        fpga.part: xc7a35tcpg236-1
        clock.period: 10 ns

.. code-block:: bash

    xeda run yosys_fpga+vivado_impl blinky.yaml                              # reports and results
    xeda run yosys_fpga+vivado_impl blinky.yaml -s vivado_impl.bitstream=$PWD/blinky.bit # and a bitstream
    xeda run yosys_fpga+vivado_impl+openfpgaloader blinky.yaml --dry-run     # plan the loader too

``fpga`` and ``clocks`` are shared along the edge, so one section gives them to both flows, and the
clock period is the constraint of Vivado. Xeda writes the bitstream
when ``bitstream`` is set, or when a flow after ``vivado_impl`` needs it, such as
``openfpgaloader``. A bitstream needs every port to be constrained. Without ``bitstream``, Vivado
stops after routing, and the flow reports timing and utilization only. The results are those of
``vivado_synth`` (``fmax``, ``wns``, ``lut``, ``ff``, ``dsp`` and others), read from the reports of
Vivado for the routed design. ``impl.strategy`` and ``impl.steps`` choose the steps and their
options as for ``vivado_alt_synth``. Only 7-series parts were tested.

Files of the routed design
~~~~~~~~~~~~~~~~~~~~~~~~~~

``vivado_impl`` writes the same files as ``vivado_alt_synth``, switched on by the settings of the
same names: ``write_checkpoint``, ``write_netlist`` and ``write_timing_netlist``. Each file is a
declared output, with the same name and type as in the synthesis flows, so ``vivado_postsynth_sim``
and ``vivado_power`` can read them. The checkpoint after placement and the exported constraints are
artifacts (``checkpoint_place`` and ``xdc_exported``) and not declared outputs. There is no synthesis checkpoint, because there is no
synthesis.

.. list-table::
    :header-rows: 1

    * - Setting
      - Output
      - File
    * - ``write_checkpoint``
      - ``checkpoint_route``
      - ``checkpoints/post_route.dcp`` (and ``post_place.dcp`` beside it)
    * - ``write_netlist``
      - ``netlist``
      - ``outputs/impl_funcsim.v`` (and the constraints ``outputs/impl.xdc``)
    * - ``write_timing_netlist``
      - ``netlist_timing``, ``sdf``
      - ``outputs/impl_timesim.v``, ``outputs/impl_timesim.sdf`` (slow corner)
    * - ``bitstream``
      - ``bitstream``
      - the file the setting names

The consumers take ``vivado_synth`` by default, so bind them to ``vivado_impl`` as for
``vivado_alt_synth`` (see `Related inputs`_). The chain check sees declarations only, so
``yosys_fpga+vivado_impl+vivado_power`` passes it, but planning refuses it until the three inputs
of the simulation that makes the activity come from ``vivado_impl`` too. Add these items to ``-s``
(the chain binds the checkpoint itself; use the same items with ``vivado_postsynth_sim`` to
simulate the routed netlists alone):

.. code-block:: text

    -s vivado_postsynth_sim.inputs.netlist=vivado_impl.netlist vivado_postsynth_sim.inputs.netlist_timing=vivado_impl.netlist_timing vivado_postsynth_sim.inputs.sdf=vivado_impl.sdf

The power report needs a testbench in the design (``tb``), as for the other Vivado flows.

The EDIF netlist
~~~~~~~~~~~~~~~~

``yosys_fpga`` writes ``netlist.edif`` beside its JSON netlist, with ``write_edif -pvector bra``,
when its settings make a Xilinx synthesis flat. That means ``flatten: true``, or ``flatten`` unset
and ``synth_pass_only`` off; no ``keep_hierarchy`` (the setting, or an attribute of that name in
``set_mod_attribute`` or ``set_attribute``); no ``black_box``; and no ``stop_after``. Nothing asks
for the file, so ``yosys_fpga+nextpnr`` and ``yosys_fpga+vivado_impl`` share one synthesis run.
``netlist_edif`` names the file, or a location that Xeda delivers it to. Vivado reads a flat
netlist only: for a hierarchical one it finds the modules undefined and treats them as black boxes.
So where the settings show a hierarchy, the synthesis writes no EDIF netlist, and Xeda refuses
``yosys_fpga+vivado_impl`` while planning and names the setting (``flatten`` for ``flatten:
false``). The synthesis itself is not refused, and ``netlist_edif`` is an error where none is
written. The settings cannot show a ``(* keep_hierarchy *)`` attribute in the HDL, or one that the
design gives in ``rtl.attributes``, but the netlist does show it. ``vivado_impl`` reads the netlist
before it starts Vivado, and stops with the modules named.

Pin constraints name the ports as the netlist does. Yosys writes a one-bit bus (``input [0:0] a``)
as the scalar port ``a``, so its constraint is ``get_ports a``, and ``get_ports {a[0]}`` matches
nothing. A port that no constraint matches stops ``write_bitstream``.

A netlist from elsewhere
~~~~~~~~~~~~~~~~~~~~~~~~

List the netlist in ``rtl.sources``. The ``.edf`` and ``.edif`` suffixes are typed ``Edif``, and
``xeda run vivado_impl blinky.yaml`` then runs no synthesis. Whatever the file is called, the flow
copies it to ``<top>.edif`` in its run directory, because Vivado finds the top module of an EDIF
netlist by the name of its file. The netlist has to be flat, and written with the ranges of its
buses. In Yosys, run ``synth_xilinx -flatten -top <top>``, then ``write_edif -pvector bra
<top>.edif``. The flow stops before it starts Vivado for a netlist whose instances refer, as
library cells, to modules that the netlist itself defines, which is how Yosys writes a hierarchy.
It cannot tell a black box from a primitive, and it cannot see a bus written without its range:
Vivado reads such a bus with its bits reversed, and says nothing about it. A Verilog netlist is not
an input. When Vivado reads a Verilog netlist, it drops the contents of a block RAM that has
undefined bits, and it warns only with a critical warning (``[Netlist 29-72]``).

.. _yosys-standard-cell-mapping:

Yosys standard-cell mapping
===========================

``yosys`` maps a design to a standard-cell library when the flow has ``liberty`` files, a
``platform`` or a ``platform_file``. Mapping to library cells and mapping to the generic gates or
LUTs of Yosys contradict each other, so ``gates`` or ``lut`` together with one of these three is
refused. The platform supplies the Liberty files, the mapping files, the tie and buffer cells, and
the defaults that this section describes. Set ``platform`` to a bundled platform name, or
``platform_file`` to a platform of your own (see
:doc:`platforms`).

``yosys`` has two netlist outputs. A run that writes the Verilog netlist (``netlist_verilog``)
writes exactly one of them. ``netlist`` (type ``VerilogNetlist``) is written when the run maps to a
Liberty library: ``liberty``, ``platform`` or ``platform_file`` is set, and ``gates`` and ``lut``
are not. A Liberty mapping with ``nosynth`` is refused. ``netlist_generic`` (type
``GenericVerilogNetlist``) is written in all other cases: ``gates``, ``lut``, ``nosynth``, or no
platform and no ``liberty``. ``results.json`` records the
netlist of a run under ``outputs.netlist`` or ``outputs.netlist_generic``, whichever the run
wrote. The ``netlist_verilog`` setting and the delivered file are the same for both.
``openroad_place`` takes only ``netlist``, because a netlist of the cells of Yosys has no Liberty
library.

Reading the sources
-------------------

``yosys``, ``yosys_fpga`` and ``yosys_sim`` read Verilog sources with ``read_verilog``. ``yosys`` and
``yosys_fpga`` read the sources of ``rtl``. ``yosys_sim`` reads the sources of ``rtl`` and of ``tb``.
When these sources include a SystemVerilog source and ``systemverilog`` is ``slang``, one
``read_slang`` reads all their Verilog and SystemVerilog sources together, in design order, as
OpenROAD-flow-scripts does. The sources are then one compilation. A module or a package that one
file declares is known in all the others. ``read_systemverilog_flags`` apply to that command, and
``read_verilog_flags`` do not apply to the Verilog sources it reads. The command always has
``--best-effort-hierarchy``. ``read_systemverilog_flags`` cannot repeat it or a flag that the
script sets itself (``--top``, ``-D``, ``--define-macro``, ``-I``, ``--include-directory``, ``-G``
and ``--blackboxed-module``), and Xeda refuses such a flag before the run. It refuses
``--extern-modules`` too: yosys-slang always has it on and warns that the flag is deprecated. The
``yosys_sim`` flow reads
SystemVerilog with the built-in reader unless ``systemverilog`` says otherwise.

When ``read_slang`` reads the design and its top module is not VHDL, the command also sets the
parameters of the top module, with ``-G NAME=VALUE`` as OpenROAD-flow-scripts does, and the script
has no ``chparam``. GHDL sets the generics of a VHDL top module, and the command then has no
``-G``. slang elaborates a module while
it reads the sources, so ``chparam`` cannot change a parameter afterwards. An integer, a sized
literal such as ``7'b0101001``, a boolean (``1'b1`` or ``1'b0``), a string and a real number all
reach the top in the form that slang needs. Xeda writes a string value between double quotes
without an escape, so a double quote inside the value would end it, and Xeda refuses such a
parameter when slang reads the design. The tokenizer of a Yosys script (not of a Tcl script) also
ends a value at whitespace, so Xeda refuses whitespace when it writes a Yosys script. Change the
value, or set ``systemverilog: default``.

slang resolves every module instance when it reads the sources. So the script reads the files of
``verilog_lib``, and the Liberty files that the flow reads itself, before the ``read_slang``
command. The script reads VHDL sources after it. A top module in Verilog or
SystemVerilog cannot instantiate a VHDL entity.

A design with Verilog sources only still uses ``read_verilog`` and ``chparam``, and so does a design
that sets ``systemverilog: default``.

The mapping script
------------------

Xeda writes the mapping as a Yosys script, or as a Tcl script when an option needs Tcl (see `Options
that need Tcl`_). Xeda selects the format, and no setting chooses it. The list below is the default
mapping, in the order of OpenROAD-flow-scripts, and both formats hold these commands. The options
that need Tcl add or replace commands: operator wrapping replaces the fine part of ``synth`` with
``wrap_operators``, and hierarchical synthesis adds ``keep_hierarchy -min_cost``. In both formats,
``abc.mapper: abc_new`` replaces ``abc``. The script in the run directory, ``yosys_synth.ys`` or
``yosys_synth.tcl``, has every command. The main steps are these:

.. code-block:: text

    read_liberty -overwrite -setattr liberty_cell -lib <file>  # each Liberty file, as cells
    read the design; proc; flatten                    # flatten, unless flatten: false
    techmap -map <map>                                # techmap_files at pre_synth
    synth -run :fine                                  # the coarse part of synth
    memory_libmap; techmap -map <map>                 # memory.libmap, memory.techmap
    abc -dff -script <retiming script>                # sequential.retime_modules only
    techmap -map <map>                                # techmap_files at post_coarse
    synth -run fine: -noabc                           # the fine part of synth
    chformal -remove; rename -wire; opt -purge
    extract_fa; techmap -map <adder map>              # arithmetic.adder_map
    techmap; opt -fast -purge
    dfflegalize; techmap -map <latch map>             # sequential.latch_map
    techmap -map <map>                                # techmap_files at pre_dff
    clockgate                                         # sequential.clock_gating.enabled only
    dfflegalize; dfflibmap -liberty <file>            # or the flip-flop map, sequential.dff_map
    techmap -map <map>                                # techmap_files at post_dff
    opt; setundef -zero                               # finish.tie_undefined
    abc -liberty <file>                               # the logic mapping; -D <ps> with abc.delay_target
    splitnets; opt_clean -purge; hilomap; insbuf
    rmports; autoname; attrmap; check -assert -mapped
    write_verilog                                     # the netlist

Some steps run only when a setting asks for them. The comments name those settings.

With ``prep``, the script runs ``prep`` with its flags in place of ``proc`` and ``flatten``. Xeda
adds ``-flatten`` unless ``flatten`` is false, and ``-top`` with the top module. ``coarse.latches``
is an option of the ``proc`` that ``prep`` replaces, so Xeda refuses it with ``prep``.

Xeda reads each Liberty file as it is. It does not patch, merge or write a Liberty file. Each file
goes to ``dfflibmap`` and to ``abc``. ``sequential.dff_liberty`` names a flip-flop file that
replaces the Liberty files on ``dfflibmap``. ``abc`` still reads all of them.

The cells that the flow must not use reach ``dfflibmap`` and ``abc`` as ``-dont_use`` words, one
word for each cell. The cells of the platform come first, then the cells of ``dont_use_cells``, and
each name appears once. A name is a glob pattern: ``*`` matches any number of characters, ``?``
matches one character, and ``[...]`` matches one character of a set. Xeda passes each name as it
is.

Xeda refuses ``dont_use_cells`` together with ``gates`` or ``lut``. Those settings map to generic
cells, which have no library cells to exclude.

Settings groups
---------------

The other settings of the mapping are in seven groups, one for each stage. A group holds the
settings of one stage, and its common settings are these:

``hierarchy``
    The modules that stay separate after the flattening, the separator of flattened names, and
    the optimization across module boundaries. Common setting: ``hierarchy.keep_min_cost`` (Tcl
    only).

``coarse``
    The coarse passes of ``synth``: finite state machines, resource sharing, the report of
    latches, and the removal of flip-flops with a SAT solver. No common setting.

``arithmetic``
    The mapping of adders and other operators: the carry architecture, the full-adder map, the
    Booth multipliers and the operator wrapping. Common settings: ``arithmetic.adder_architecture``,
    ``arithmetic.adder_map`` and ``arithmetic.extract_fa``.

``memory``
    The mapping of memories to library cells, and the memory size limit. No common setting.

``sequential``
    The latches, clock gates, flip-flops and retiming, and the conversion of tri-state buffers.
    Common setting: ``sequential.clock_gating``.

``abc``
    The logic mapping with ABC: the strategy, the driving cell and the load of the ports, and the
    delay target. Common settings: ``abc.strategy``, ``abc.driver_cell`` and ``abc.load``. The
    mapping passes no ``-D`` option to ``abc`` unless ``abc.delay_target`` is set, as
    OpenROAD-flow-scripts does. ``abc.delay_target: auto`` passes the clock period whenever the flow
    has a clock. ``abc.delay_target`` and ``abc.max_slew``
    are times and ``abc.load`` is a capacitance. Each needs a unit, such as ``500 ps`` or
    ``3.9 fF`` (see :ref:`quantities`). ABC reads picoseconds and femtofarads, and Xeda converts.
    ``abc.max_slew`` is at least 1 ps and a whole number of picoseconds. ``abc.dress`` passes
    ``-dress`` to ``abc``.
    It is off by default. It is experimental in ABC: with a Liberty library it maps to LUTs
    instead of library cells (YosysHQ/yosys#3644), and it fails when ``abc`` retimes
    (berkeley-abc/abc#445).
    ``abc.mapper: abc_new`` maps with the ``abc_new`` command of yosys instead, in a ``ys`` or a
    ``tcl`` script. The command is experimental in yosys. It maps with a script that works on a GIA
    and ends in a mapped one (``&nf``): ``abc_script``, or else the script
    ``abc_speed_gia_only.script`` of OpenROAD-flow-scripts that Xeda writes into the run directory.
    With ``arithmetic.wrap_operators``, each wrapped operator maps with its own script unless
    ``abc_script`` replaces it. Xeda refuses ``abc.strategy`` other than ``area``, because those
    scripts end in a network, and ``abc.liberty_args`` and ``abc.dress: true``, which ``abc_new`` has
    no option for.

``finish``
    The commands after the mapping: the undefined values, the tie and buffer cells, the formal
    cells, the names of the objects, and the checks. Common settings: ``finish.tie_undefined``,
    ``finish.tie_cells`` and ``finish.buffer_cell``.

The setting ``techmap_files`` is not a group. It lists Verilog maps that ``techmap`` applies at the
point that each entry names in ``when``: ``pre_synth``, ``post_coarse``, ``pre_dff`` or
``post_dff``. A bare path is a map at ``pre_dff``. Maps at one point run in the order of the list.

``xeda list-settings yosys --tier common`` lists the common settings. ``xeda list-settings yosys
--tier expert`` lists every setting, which is also the default.

Options that need Tcl
---------------------

Some options need a Tcl script. When one of them is set, Xeda writes the script in Tcl, and
otherwise in the script language of Yosys, which every build runs. A Tcl script needs a yosys
build with Tcl support: a build without it fails, and the log of Xeda names the option.

``hierarchy.keep_min_cost``
    Keeps each module whose cost is above this number of NAND2 gate equivalents as a module of its
    own. The other modules are flattened. It is refused with ``flatten: false``.

``arithmetic.wrap_operators``
    Wraps each wide ``$alu`` and ``$macc`` cell in a module for each architecture, so that the
    place and route tool can swap them. The first architecture in ``arithmetic.wrapped_adders``
    or ``arithmetic.wrapped_multipliers`` builds the module that the design instantiates. The
    netlist keeps the attributes that the swap reads (``arithmetic_operator``,
    ``implements_operator``, ``architecture`` and ``source_cell``). With ``abc.mapper: abc_new``,
    ABC maps each wrapped operator with the script that the operator carries, as
    OpenROAD-flow-scripts does. With ``abc``, ABC maps every module with the script of
    ``abc.strategy``.
    Xeda refuses ``netlist_attrs: false`` and a ``netlist_unset_attributes`` entry that names one
    of these attributes.

``memory.max_bits``
    Stops the run when a memory is larger than this many bits. The error suggests raising
    ``memory.max_bits`` or setting ``memory.mock_large``. ``memory.mock_large`` shrinks each such
    memory to one row, as OpenROAD-flow-scripts does. The netlist is then not a correct
    implementation of the design. ``memory.keep_mocked`` (true by default) gives the module of a
    shrunk memory the ``keep_hierarchy`` attribute. That attribute keeps the module separate only
    when nothing flattened it before.

Settings that a liberty mapping refuses
---------------------------------------

A liberty mapping runs its own elaboration and mapping, and it ends with the tail of
OpenROAD-flow-scripts. Xeda refuses these settings with such a mapping, and each message names the
setting:

* ``abc_dff: true``. The mapping maps the flip-flops with ``dfflibmap`` before ``abc`` runs, so
  ``-dff`` has no effect. Use ``sequential.retime_modules`` to retime. Set it to false or delete
  it.
* ``post_synth_opt: true``. The mapping runs no extra ``opt`` after ``synth``, so the setting has
  no effect. Use ``coarse.opt_dff_sat`` to add ``-sat`` to the ``opt`` that follows ``synth``. Set
  it to false or delete it.
* ``nosynth: true``. Mapping to library cells needs ``synth`` to reduce the design to gates
  first. Set it to false or delete it.
* ``noabc: true``. The mapping always maps with ``abc``. Set it to false or delete it.

A group setting that acts on a liberty mapping, such as ``abc.load``, is refused without a
``platform``, ``platform_file`` or ``liberty``.

Defaults from the platform
--------------------------

A leaf whose value is ``null`` takes the value of the platform when the platform has one. These are
``abc.driver_cell`` (the driving cell), ``abc.load`` (the load on the outputs), ``finish.tie_cells``
and ``finish.buffer_cell``. Three leaves take the word ``platform``, which uses the map of the
platform: ``arithmetic.adder_map``, ``sequential.latch_map`` and ``sequential.clockgate_map``. Each
of them uses its ``*_file`` setting first, when that is set, and ``none`` turns the map off.
The clock gate map of ``sky130hd`` is a file that Xeda ships. It defines the module
``OPENROAD_CLKGATE`` (ports ``CK``, ``E`` and ``GCK``), as the clock gate maps of
OpenROAD-flow-scripts do. The module is the cell ``sky130_fd_sc_hd__dlclkp_1`` when the macro
``OPENROAD_CLKGATE`` is defined (``defines`` of the flow), and a wire from ``CK`` to ``GCK``
otherwise. The flow reads the clock gate map with the same ``defines`` as the sources.
A value that you set replaces the value of the platform. The Liberty files you list in ``liberty``
replace the Liberty files of the platform. ``dont_use_cells`` adds to the cells of the platform.

Removed settings
----------------

``yosys`` refuses these settings. Each error names the replacement.

.. list-table::
   :header-rows: 1

   * - Removed setting
     - Use instead
   * - ``optimize``
     - ``abc.strategy``. Use ``speed_roundtrip`` for ``speed`` and ``yosys`` for ``null``.
   * - ``abc_driver_cell``
     - ``abc.driver_cell``
   * - ``abc_load_in_ff``
     - ``abc.load``
   * - ``adder_map``
     - ``arithmetic.adder_map_file`` for a file, or ``arithmetic.adder_map: none``
   * - ``clockgate_map``
     - ``sequential.clockgate_map_file`` for a file, or ``sequential.clockgate_map: none``
   * - ``dff_liberty`` and ``dff_library``
     - ``sequential.dff_liberty``
   * - ``other_maps``
     - ``sequential.latch_map_file`` for the latch map, ``sequential.latch_map: none`` for no
       latch map, and ``techmap_files`` for the other maps
   * - ``hilomap``
     - ``finish.tie_cells``
   * - ``insbuf``
     - ``finish.buffer_cell``
   * - ``merge_libs_to``
     - None. Xeda does not merge Liberty files. Delete the setting, since ``dont_use_cells``
       reaches ``dfflibmap`` and ``abc`` as ``-dont_use``.
   * - ``retime``
     - ``abc_dff``, which passes ``-dff`` to ``abc`` (not with a liberty mapping), and
       ``abc_flags`` for more options of ``abc``. To retime the modules of a liberty mapping, use
       ``sequential.retime_modules``.
   * - ``netlist_verilog_extmem``
     - ``netlist_verilog_flags: [-extmem]``

Example
-------

The file below sets several of these settings. It is a design file whose ``yosys`` section uses
nested tables and dotted keys.

.. code-block:: yaml

    # settings-groups.yaml
    name: settings_groups
    rtl:
      top: top
      sources:
        - top.v
    flows:
      yosys:
        clock.period: 2 ns
        liberty:
          - cells.lib
        abc:
          strategy: speed
          load: 0.5 fF
        arithmetic.adder_map: none
        finish.tie_undefined: none
        sequential:
          clock_gating:
            enabled: true
            min_width: 4
        techmap_files:
          - path: maps/cells.v
            when: pre_dff

OpenROAD place and route
========================

Four flows take a gate-level netlist through OpenROAD to a routed design. Each flow hands an
OpenROAD database (``.odb``) and an SDC file to the next one:

.. code-block:: text

    yosys -> openroad_place -> openroad_cts -> openroad_grt -> openroad

``openroad_place``, ``openroad_cts`` and ``openroad_grt`` each run one OpenROAD process.
``openroad`` runs two: the first routes the design in detail, and the second writes the final
outputs. With ``save_images``, a third process saves the images of the routed design.

``yosys`` is the default producer of the netlist, so ``xeda run openroad`` and
``xeda run yosys+openroad`` plan the same five flows. A changed setting of a late flow reruns only
that flow and the flows after it. A shared setting, such as ``wire_rc`` or ``platform``, belongs to
every flow of the chain, so its change reruns all of them. Every flow needs a ``platform`` (see
:doc:`platforms`), and the PDK files of the platform must be in the PDK store
(``xeda pdk install nangate45``).

The flows follow the order of the stages of OpenROAD-flow-scripts. Where a setting has the default
of OpenROAD-flow-scripts, of the tool or of the platform, its description says so. Run
``xeda list-settings <flow> --tier common`` for the settings that most designs change, and
``xeda list-settings <flow>`` for all of them.

The flows
---------

``openroad_place``
    Reads the netlist and the constraints. It makes the floorplan, places the tap cells, builds
    the power grid, places the pins and the cells, optimizes the design and legalizes the
    placement. It writes ``place.odb`` and ``place.sdc``. Its groups are ``design``,
    ``floorplan``, ``tapcell``, ``pdn``, ``io``, ``global_placement``, ``resize``, ``arith_swap``,
    ``detailed_placement``, ``routing`` and ``tie``. The constraints are the SDC files of the
    design, then the clocks of ``clocks``, then ``sdc_files``.
``openroad_cts``
    Builds the clock tree, legalizes the placement and repairs the timing with propagated clocks.
    It writes ``cts.odb`` and ``cts.sdc``. Its groups are ``buffers``, ``sink_clustering``,
    ``macro_clustering``, ``tree``, ``balance``, ``ndr``, ``characterization``,
    ``repair_clock_nets``, ``legalize`` and ``repair``.
``openroad_grt``
    Routes the design globally, repairs the design and the timing with the parasitics of the
    route, and repairs the antenna violations where the platform has a diode that the router can
    use. It writes ``grt.odb``, ``grt.sdc`` and the route guides ``grt.guide``. Its groups are
    ``pin_access``, ``congestion``, ``router``, ``legalize``, ``repair`` and ``antenna``.
``openroad``
    Routes the design in detail, repairs the antenna violations of the route, places the filler
    cells, and writes and reports the final design. Its groups are ``detailed_route``, ``ndr``,
    ``antenna``, ``fill``, ``extraction``, ``reports``, ``ir_drop`` and ``gds``.

Settings that travel in the database
------------------------------------

The database keeps the routing layers (``routing.signal_layers``, ``routing.clock_layers``), the
layer adjustments (``routing.layer_adjustments``), the limits of the sizing
(``resize.opt_config``), the options of the global sizing (``resize.global_sizing``) and the
cells that the resizer must not touch (``design.dont_touch``). These settings belong to
``openroad_place`` only. A change of one of them reruns ``openroad_place`` and every flow after
it.

The database keeps neither the wire resistance and capacitance nor the way it was read.
``wire_rc`` and ``hierarchical`` are therefore settings of every OpenROAD flow, and they must agree
along the chain (see `Producers and consumers`_). ``wire_rc`` replaces the wire RC of the platform
layer by layer. ``dont_use_cells`` adds to the cells that the platform excludes.

Each OpenROAD flow also has the shared setting ``liberty``. It names the
Liberty files that the flow times against, in place of the Liberty files of the corner of the
platform. The platform model still comes from the platform: the units, the tie cells, the wire RC
and the site. So the platform files must be installed. The flow refuses a ``liberty`` file whose
time unit differs from the time unit of the platform, because the stages scale all times by the
unit of the platform. OpenSTA reads a time unit only as 1, 10 or 100 and a unit (``1ns``, ``10ps``)
without spaces. It reads ``1000ps`` as ``1ps`` and ``1.0ns`` as one second, so the flow refuses any
other spelling. OpenROAD also reads the wire capacitance of the platform in the capacitance unit of
the first Liberty file, so the flow refuses a first file with another capacitance unit. A later
file can have its own. ``liberty`` must agree along the chain with the same files in the same order
(see `Producers and consumers`_).

The verdict of the last flow
----------------------------

``openroad`` judges the routed design with three checks, all on by default:

``fail_timing``
    A negative setup or hold slack rejects the run.
``fail_drc``
    A design rule violation that the detailed route leaves rejects the run.
``fail_antenna``
    An antenna violation that remains after the repair rejects the run.

One rejection names every check that failed. The run keeps its outputs and its trace, and the next
launch reports the same rejection again without running OpenROAD, until a setting, an input or
the outputs change. A check that you switch off does not reject the run, but its value must still
be in the metrics: a missing or malformed value fails the run.

``openroad_place`` stops on an illegal placement (``detailed_placement.check: fail``, as
OpenROAD-flow-scripts does). Set it to ``report`` to print the violations and go on.

Outputs and results
-------------------

``openroad`` writes ``final.odb``, ``final.sdc``, ``final.def``, the netlist ``final.v`` without
physical-only cells, ``final.sdf``, the abstract ``final.lef``, ``final.cdl`` when the platform
gives CDL files, and ``final.spef`` when OpenRCX extracts the parasitics
(``extraction.method``). ``write_timing_model`` adds the Liberty model ``final.lib``, and
``write_gds`` adds the layout ``final.gds``, which KLayout writes from the DEF file and the GDSII
files of the platform. ``save_images`` saves images of the routed design. The results hold the
slack, the area, the power and the counts of the violations. The IR drop of each supply net is in
a report in the directory ``reports`` of the run directory.

When a stage fails, its process writes the database of that moment as ``<flow>-failed.odb`` in
the run directory, for example ``openroad_cts-failed.odb``. Open it in OpenROAD to see where the
stage stopped. The flow deletes it before its next process starts.

Example
-------

The GCD in ``examples/bluespec/gcd`` has one design file for a simulation, for the ASIC chain, for
Vivado and for two FPGA targets. The section ``flows.yosys`` holds the settings that reach the four
OpenROAD flows. Every other setting keeps its default:

.. code-block:: yaml

    # openroad-gcd.yaml: the design file examples/bluespec/gcd/gcd.yaml.
    name: gcd
    description: >-
      GCD accelerator in BSV with a Get/Put (Server) interface. It deals requests round-robin, through
      bsc library FIFOs, to two binary-GCD engines. The engine is a module synthesized separately in
      another package. The testbench checks 200 directed and LFSR-driven requests against Euclid's
      algorithm.
    rtl:
      sources: []
      top: mkGcdUnit
      clock.port: CLK
    dependencies:
      - "gcd-library.yaml"
    tb:
      sources:
        - "tb/TbGcdUnit.bsv"
      top: mkTbGcdUnit
      # Negative test: defining the macro XEDA_INJECT_BUG plants a bug in the design. The testbench
      # must catch it (non-zero exit).
      # defines.XEDA_INJECT_BUG: true
    flows:
      # ASIC place and route on nangate45: `xeda run openroad gcd.yaml`. The shared settings reach the
      # four OpenROAD flows along the chain.
      yosys:
        platform: nangate45
        clock.period: 1.5 ns
      # Vivado synthesis of the module on its own: `xeda run vivado_synth gcd.yaml`.
      vivado_synth:
        fpga.part: xc7a100tcsg324-1
        clock.period: 10 ns
        out_of_context: true
    # The FPGA configurations are resource and timing estimates without pins. A board build needs an
    # I/O wrapper and constraints.
    targets:
      # `xeda run yosys_fpga+nextpnr gcd.yaml --target ecp5`
      ecp5:
        flows:
          yosys_fpga:
            fpga.part: LFE5U-85F-6BG381C
            clock.period: 20 ns
          nextpnr:
            lpf_allow_unconstrained: true
      # `xeda run yosys_fpga gcd.yaml --target artix7`. Synthesis only: nextpnr-himbaechel of openXC7
      # refuses unconstrained I/O, and Xeda refuses a Xilinx nextpnr run without XDC files.
      artix7:
        flows:
          yosys_fpga:
            fpga.part: xc7a100tcsg324-1
            clock.period: 10 ns

The design has Bluespec sources, so ``xeda run openroad examples/bluespec/gcd/gcd.yaml`` runs
``bsc`` first, to convert them to Verilog (see `Converted designs`_). It plans ``bsc``, ``yosys``, ``openroad_place``,
``openroad_cts``, ``openroad_grt`` and ``openroad``. The FPGA settings are resource and timing
estimates without pins. A board build needs an I/O wrapper and constraints.

The physical settings take a quantity with its unit (see `Physical quantities and units`_). The
``openroad`` refuses its removed settings, and each message names the setting to use or says why
there is none.

Bluespec
========

``bsc`` and ``bsc_sim`` compile Bluespec with the Bluespec compiler, ``bsc``. Bluespec is BSV
(``.bsv``) or BH, Bluespec Classic (``.bs``). ``bsc`` generates Verilog for ``rtl.top``.
``bsc_sim`` compiles a Bluespec testbench and simulates it. Both need bsc 2026.07.1 or newer, which
Xeda checks when the flow starts.

Bluespec compiles packages in source order, and the package that defines the top module must come
last. For ``bsc``, the last Bluespec source in ``rtl.sources`` must define ``rtl.top``. For
``bsc_sim``, the last one in ``tb.sources`` must define ``tb.top``. For a design without a
testbench, the last one in ``rtl.sources`` must define ``rtl.top``. The name of a package is the
stem of its file, so a design with several packages lists the file of each package, the top last.

``rtl.defines`` and ``rtl.parameters`` (and, for ``bsc_sim``, those of the testbench on top of the
RTL's) are passed to bsc as preprocessor macros. The preprocessor of bsc reads BSV only, so a BH
(``.bs``) source sees the macros only through the C preprocessor. Set ``cpp: true``, which also
feeds the macros to it. Without it, Xeda warns about a design that defines macros and whose
Bluespec sources are all BH.

``bsc`` also makes the output ``design``: the design with the generated Verilog in place of the
Bluespec sources. It is what the flows that read Verilog take (see `Converted designs`_).

The output ``design`` of ``bsc`` lists the files that a downstream synthesis or simulation flow
needs. It holds the generated modules and the Verilog sources of the design itself (listed where
they are). It also holds the modules of the bsc library and the modules imported with
``import "BVI"`` that the design instantiates and that are on the Verilog search path. Xeda copies
those into ``verilog_out_dir``. A module that the generated Verilog instantiates and that no
Verilog file defines (a vendor primitive, for instance) is left out of the list, with a warning,
and the downstream tool must provide it. With ``positive_reset`` (on by default), every file that
``bsc`` generated or copied begins with a Verilog macro definition for ``BSV_POSITIVE_RESET``, so
the generated and library modules reset active-high. The Verilog sources of the design itself stay
unchanged. A first file, ``bsv_defines.v``, defines the macro ahead of them, which sets their reset
polarity only where they read the macro themselves. Name the reset port with ``reset_prefix`` if a
downstream flow expects one. ``bsc`` and ``bsc_sim`` refuse a design that defines
``BSV_POSITIVE_RESET`` while ``positive_reset`` is on, because bsc defines the macro itself.

``bsc_sim`` runs the testbench with Bluesim (the default), the cycle-based simulator of bsc, or
with a Verilog simulator through the ``-vsim`` link step of bsc: Verilator, Icarus Verilog or
another simulator that bsc supports. Every accepted backend (listed below) requires an observed
``$finish`` or a confirmed requested limit, with no runtime event reaching ``fail_severity``
(default ``error``). The argument of ``$finish(n)`` is a verbosity level and not an exit status. A
requested Bluesim ``max_cycles`` passes only with the measured cycle count and the end tick. An
early explicit finish remains valid. A silent exit 0 and a drained event queue fail.
``bsc_sim`` also fails before the simulation if the module that it simulates has methods: nothing
calls them, so the simulation would not end. Simulate a testbench module with an ``Empty``
interface (``tb.top``), or, with Bluesim, set ``max_cycles`` to bound the run.
``bsc_sim`` refuses a run directory whose path has whitespace, with every simulator, before
anything is created and when planning, because the link step of bsc runs its tools through a shell
without quoting. Use a run root without whitespace (``--run-root``).

.. code-block:: bash

    xeda run bsc examples/bluespec/gcd/gcd.yaml
    xeda run bsc_sim examples/bluespec/gcd/gcd.yaml -s bsc_sim.simulator=verilator

Bluesim reports no ``sim.time``. Its kernel counts unitless ticks (10 ticks for each clock cycle
of the default clock), and the ``1 us`` timescale that Xeda sets labels only the waveform. A time
in microseconds would be a time that the model does not have. ``sim.evidence.cycles`` has the
cycle count. ``sim.evidence.time`` and the times of its events are kernel ticks, so
``sim.evidence.time_unit`` is null. A ``$finish`` at another tick than the end of the run fails. The Verilog simulators that ``bsc_sim`` links report their own simulated time.

.. _bsc-reads:

What bsc reads
--------------

The ``bsc`` and ``bsc_sim`` flows control the files that bsc finds by name. These are an imported
package (``.bsv``, ``.bs`` or ``.bo``), a BSV ``include`` (and, with ``cpp``, a ``#include`` of a
BH source that the C preprocessor resolves), an elaborated module (``.ba``), and a Verilog module
on the search path of bsc. The flows let bsc find a file only in the places listed below.
The listed sources and the ``search_paths`` folders reach bsc through links in the run directory.
The ``verilog_search_paths`` and ``installed_libraries`` folders reach bsc as they are. The output
folders of bsc itself (``bobj_dir`` and the Verilog output folder) come first on its paths, and
every run empties them first. A file that the design and the settings do not name is not there, so
bsc cannot find it by its name. Xeda records every listed file and every file of a search folder as
an input of the run. A ``verilog_search_paths`` folder that does not exist fails a run with a
Verilog backend. Bluesim does not use these folders, so it does not check them. ``bsc`` also checks
the names of the Verilog sources of ``tb``, since it puts them on its Verilog path.

bsc finds a package, an include file or a Verilog module only in these places:

- the Bluespec sources and the Bluespec headers that the design lists (``bsc_sources/``);
- the Verilog sources that the design lists, for ``import "BVI"`` (``bsc_verilog/``);
- the ``search_paths`` folders (``bsc_search/<i>/``) and the ``verilog_search_paths`` folders;
- the folders of ``installed_libraries`` and the libraries of bsc.

A file that lies beside a listed source is not read unless the design lists it. So a package that
the design imports must be a listed source or lie in a ``search_paths`` folder. An ``include`` file
must be a listed source of type ``BluespecHeader``, or lie in a ``search_paths`` folder. If the
design imports or includes a file that none of these gives, bsc fails, and the error text says how
to fix it. Every run compiles every package again: it empties ``bobj_dir`` first.

Include files
~~~~~~~~~~~~~

A file with the suffix ``.bsvi`` has the type ``BluespecHeader``. Give another include file, such
as a ``.defines`` file or a ``.bsv`` fragment, the source entry ``type: BluespecHeader``. bsc never
compiles a header. It reads the header through the ``include`` of a Bluespec source. A listed header
is a link by its file name alone, so an ``include`` with a folder part (``cfg/x.bsvi``) needs a
``search_paths`` folder. A change of a header runs the flow again. With ``cpp``, a listed ``CHeader``
is also a link beside the listed sources, where a BH source finds a quoted ``#include``.

.. code-block:: yaml

    # bsc_includes.yaml
    name: bsc_includes
    rtl.top: mkTop
    rtl.sources:
      - Config.bsvi
      - file: Widths.defines
        type: BluespecHeader
      - Top.bsv
    flows:
      bsc:
        installed_libraries: [FPGA/Xilinx]

Libraries
~~~~~~~~~

``search_paths`` names folders of the design (relative to the design root) that bsc searches for
packages, after the listed sources. Xeda lists each folder as the trace does: it leaves out the
metadata of version control at every depth, and the run root and every folder that holds the run
directory. The run directory has a real folder for each subfolder and a link for each file. In the
top level of each folder, bsc does not see these files:

- a compiled ``.bo`` file that has a ``.bsv`` or ``.bs`` file of the same name beside it, because
  bsc takes the newer of the two;
- a ``.bsv``, ``.bs`` or ``.bo`` file named like a package that the design lists, because the
  listed source is that package (bsc names each package after its file).

The rules apply to the top level of a folder only: bsc looks up a package only there. A file in a
subfolder is linked as it is. The log says what each folder hides. Letter case does not matter for
these rules. bsc takes every
``.bsv`` candidate of a package in all folders before any ``.bs`` candidate, and then follows the
folder order. A ``search_paths`` folder that does not exist fails the run, and so does a
``verilog_search_paths`` folder with a Verilog backend.

``installed_libraries`` names folders inside the installation of bsc, below its ``Libraries``
folder. Use it for a library that you installed into bsc. For example, bsc-contrib installed into
bsc has its Xilinx packages in ``FPGA/Xilinx``, so ``installed_libraries: [FPGA/Xilinx]`` lets a
design import them. bsc searches these folders after ``search_paths`` and before its own
libraries. A folder that does not exist fails the run, whatever the warning settings: Xeda reads
the search path that bsc resolved. The files in these folders belong to the installation, so the
trace of the run does not record them.

What is refused
~~~~~~~~~~~~~~~

The flows refuse a setting that lets bsc read or write a place that Xeda does not expect. The
refusal comes when the run is planned, and the message names the setting to use instead.

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Refused
     - Use instead
   * - ``-p`` in ``extra_flags``
     - ``search_paths`` for folders of the design, ``installed_libraries`` for folders of bsc
   * - ``-vsearch`` in ``extra_flags``
     - ``verilog_search_paths``
   * - ``-bdir``, ``-info-dir``, ``-fdir`` in ``extra_flags``
     - ``bobj_dir``, ``info_dir``, ``fdir``
   * - ``-vdir`` in ``extra_flags``
     - ``verilog_out_dir`` (``bsc``), ``sim_dir`` (``bsc_sim``)
   * - ``-simdir`` in ``extra_flags`` of ``bsc_sim``
     - ``sim_dir``
   * - ``-I``, ``-L`` in ``extra_flags`` of ``bsc_sim``
     - ``include_dirs``, ``library_dirs``
   * - ``-i``, or ``-simdir`` in ``extra_flags`` of ``bsc``
     - no setting: remove the flag
   * - ``BSC_OPTIONS`` in ``env``
     - ``extra_flags``
   * - two listed files with the same name, or names that differ only by letter case
     - rename one of them
   * - ``cleanup_bobjs``
     - nothing: delete the setting (every run compiles every package again)

A flag in this table is refused when a word of ``extra_flags`` names it, with one dash or, for a
name of two letters or more, two (``--bdir``). A word that follows ``-Xc``, ``-Xc++``, ``-Xcpp``,
``-Xl`` or ``-Xv`` is an argument for another program, so it is not checked. bsc itself refuses an
argument that starts with ``-`` for every other flag.

bsc runs without ``BSC_OPTIONS``, so a value in your shell has no effect on bsc. A change of the
value still runs the flow again, because the inherited environment is freshness evidence. The flows
warn when the variable is set.

.. _bsc-c-headers:

Headers of C and C++ sources
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``bsc_sim`` compiles the C and C++ sources of the design when the testbench imports a function
from them (``import "BDPI"``). Xeda asks the compiler to write a depfile for each source that bsc
compiles, and reads it after the run. Every header that the compiler read is then an input of the
run, with the headers that other headers include. An edit of one of them runs ``bsc_sim`` again,
even if the design does not list it.

Xeda leaves out the system headers, which the compiler does not list, the files of the SDK of the
compiler (a folder with a ``SDKSettings.json`` file, on macOS), and the files of the installation
of bsc. A source that bsc does not compile has no depfile and needs none. If bsc compiled a source
and its compiler wrote no depfile, the run fails, because the headers of that source would go
unrecorded. An option in ``c_flags`` or ``cxx_flags`` that moves the depfile (``-MF``) causes this.

Two limits remain:

- A header that the design adds later in a folder that the compiler searches earlier than the one
  it read from is not noticed. Run with ``--clean`` after you add such a header.
- ``--remote`` copies only the files that the design lists. List every header that a C or C++
  source includes as a ``CHeader`` source of the design. A listed header is an input, as before.

Messages
~~~~~~~~

bsc reads the files through the links, so its own text, on the console and in the log, names
``bsc_sources/Top.bsv`` and not the file of the design. The error text that Xeda adds to a failed
run names the real file.

Limits
~~~~~~

These are outside the guarantee above:

- a name that an ``include`` or an ``#include`` writes with an absolute path or with ``..``;
- text that the design passes to other programs: ``-Xc``, ``-Xc++``, ``-Xcpp``, ``-Xl``, ``-Xv``,
  ``link_flags``, ``verilog_link_flags`` and ``verilog_filters``;
- a header that is added later in a folder that the C compiler searches before the one it read
  from, so that it would shadow that header: Xeda does not notice it (see
  :ref:`bsc-c-headers`);
- with ``--remote``, a header of a C or C++ source that the design does not list as a ``CHeader``
  (see :ref:`bsc-c-headers`);
- with ``cpp``, the own searches of the C preprocessor: its include variables, such as ``CPATH``,
  and the system folders. A header found there is outside the guarantee, as for the C compiler of
  BDPI sources;
- the own searches of a simulator, for example Verilator, which searches its working directory;
- the contents of the ``installed_libraries`` folders, which belong to the installation of bsc;
- files that bsc reads while it elaborates a design (``openFile``).

See ``examples/bluespec/`` for self-checking designs in BSV and BH. They include a design with
several packages, one that macros size, one that imports Verilog with ``import "BVI"``, and one
that mixes BSV and BH. ``examples/bluespec/uart_link`` shows a larger design: a reliable packet
link whose bench compares the exact bytes of frames that a Python codec makes, whose cocotb tests
(``tb/cosim.yaml``) run on the Verilog that ``bsc`` makes, and which has board targets for four
boards and a host library in Python. Its ``examples/bluespec/uart_link/README.md`` file shows
how to build and use its GCD and Ascon endpoints.

.. _converted-designs:

Converted designs
=================

A Bluespec design runs on every flow that reads Verilog. The rule is general. When ``rtl.sources``
holds a language that a flow does not read, and one flow converts that language into languages the
first flow reads, the converter is the default producer of the ``design`` input of the first flow.
Today the converter is ``bsc``, which converts Bluespec to Verilog. From the repository root, run
``xeda run yosys examples/bluespec/gcd/gcd.yaml`` to run ``bsc`` first, then ``yosys`` on the
Verilog that ``bsc`` generated. The dry run shows the reason:

.. code-block:: text

    bsc  xeda_run/gcd/bsc
    yosys  xeda_run/gcd/yosys
        design <- bsc.design (the design has Bluespec sources, which yosys does not read)

A flow that reads Bluespec itself (``bsc_sim``) needs no conversion. These are the commands for the
configurations in ``examples/bluespec/gcd/gcd.yaml``:

.. code-block:: bash

    xeda run bsc_sim examples/bluespec/gcd/gcd.yaml  # Bluesim, no conversion
    xeda run openroad examples/bluespec/gcd/gcd.yaml  # ASIC place and route on nangate45
    xeda run vivado_synth examples/bluespec/gcd/gcd.yaml  # Vivado, out of context
    xeda run yosys_fpga+nextpnr examples/bluespec/gcd/gcd.yaml --target ecp5  # ECP5 place and route
    xeda run yosys_fpga examples/bluespec/gcd/gcd.yaml --target artix7  # Xilinx synthesis only

The FPGA configurations are resource and timing estimates without pins. A board build needs an I/O
wrapper and constraints. The Artix-7 target stops at ``yosys_fpga`` because ``nextpnr-himbaechel``
of openXC7 refuses unconstrained I/O, and Xeda refuses a Xilinx ``nextpnr`` run without XDC files.
``examples/bluespec/ascon`` is a larger design with the same configurations. Its ASIC clock period
is 2.0 ns.

The chain ``bsc+openroad`` and the saved binding ``flows.yosys.inputs.design: bsc`` say what the
default says, so they give the same plan as ``xeda run openroad examples/bluespec/gcd/gcd.yaml``.
A link ``bsc+X`` binds the ``design`` input of every flow in the default graph of ``X`` that
``bsc`` fits, ``X`` included.
When two flows fit, there is no default, and the plan is an error. It names the flows, and it
suggests the chain and the binding that choose one: ``yosys does not read the design's Bluespec
sources, and more than one flow converts them``.

* ``bsc`` passes every source of ``rtl`` that is neither Bluespec nor a ``BluespecHeader`` through,
  once and in the order of the design (Verilog, VHDL and constraint files, for example), before
  the modules that it generates. A ``BluespecHeader`` does not pass through: bsc reads it, and the
  derived design holds none. The flow that reads the converted design judges the sources that
  pass through as it does for any other design.
* The rest of the design is carried unchanged, ``tb`` included. A Verilog testbench or a cocotb
  testbench works on a converted design. A Bluespec testbench needs ``bsc_sim``: a Verilog
  simulator refuses it, and the error names ``bsc_sim``.
* ``--dry-run`` judges the flow on the design that ``bsc`` would derive. While ``bsc`` is stale,
  it reports the later flow as ``unknown: depends on bsc``.
* A remote run converts the design on the remote machine, so ``bsc`` must be installed there (see
  :doc:`remote`).

What reruns after an edit follows from what each flow reads:

* A comment in a Bluespec source reruns ``bsc``. It writes the same Verilog, so the flows after it
  stay up to date.
* An edit that changes the Verilog reruns ``bsc`` and the flow that reads the Verilog. The flows
  after that flow rerun when its outputs change.
* A source that passes through ``bsc`` reruns ``bsc``, because ``bsc`` hashes all of ``rtl``. The
  flow after it reruns too, when it reads that source.
* A setting of the flow that reads the converted design reruns that flow and the flows after it.
  ``bsc`` stays up to date.

.. _flow-results:

Results
=======

After the tools run, a flow parses their reports into ``results``, which Xeda writes to
``results.json`` in the run directory, as the metrics of the record (see :ref:`results-json`). The
``outcome`` of the run decides the exit status of the flow and of the process.

Each flow reports metrics of its own, and the record holds the metrics that the flow describes.
Run ``xeda list-results <flow>`` for the list.

A metric name is lower snake case. A dot joins the parts of a group (``lut_use.logic``). A
quantity has one name in every flow that reports it, such as ``fmax``, ``lut`` and ``ff``, so a
script does not need to know which flow produced the file. The record holds the described metrics
only; the record of a node in ``xeda run --json`` is the same record.

.. note::
   ``clock_frequency`` is not ``fmax`` on purpose. It is the frequency that was constrained, and not
   the maximum that was achieved.

.. note::
   Every tool times a design with its own model, so compare ``fmax`` only between runs of the same
   tool. ``nextpnr`` and Vivado, which place and route with different models, show it. For one
   Artix-7 design with a block RAM and a multiply-accumulate, ``nextpnr`` reported 453 MHz for the
   netlist from Yosys and 429 MHz for the netlist from Vivado. Vivado placed and routed the same two
   netlists and reported 241 MHz and 232 MHz. On a counter that drives LEDs, Vivado timed the
   placement and routing of ``nextpnr``, and its result differed from the report of ``nextpnr`` by
   0.14 ns.

Simulation results
==================

A simulation passes only on evidence that it ended, and not on the exit status of the simulator
alone. A cocotb run, on any simulator, needs at least one test that ran and none that failed. A run
in which every test was skipped fails. Each simulator that does not use cocotb must report a
recognized end:

* ``$finish`` (including VHDL ``std.env.finish`` and ``std.env.stop``),
* a requested and confirmed ``stop_time``,
* a measured requested ``max_cycles``, or
* the observed exit status 0 of a C++ driver that the user owns, where Xeda supports that driver
  contract.

A run fails when its record is missing or malformed, when its end is unknown, on a silent exit 0,
on an unrequested stop, and when the event queue drains without a finish. A nonzero exit status of
the tool or the driver always fails, even after a finish. Xeda saves the normalized record as
``sim.evidence`` next to ``sim.ended_by``, ``sim.time``, ``sim.errors`` and ``sim.warnings``.
``sim.time`` is an integer number of femtoseconds. It is absent when the simulator did not report
the time.

When a simulation fails these checks, ``error.message`` in ``results.json`` says what happened and
what to do. For a testbench that stops with no finish, it tells you to end the testbench with
``std.env.finish`` (VHDL) or ``$finish`` (Verilog), or to set ``stop_time``.

Every simulator flow (every ``SimFlow``) has the settings ``timeout`` and ``fail_severity``. The
default severity is ``error``, and the choices are ``warning``, ``error``, ``failure`` and
``fatal`` (``failure`` and ``fatal`` have the same rank). Any observed event at or above the
selected threshold fails the run. ``timeout`` is a number of seconds of wall-clock time. It stops
and fails each subprocess invocation that contains simulation. An invocation can combine analysis,
elaboration and simulation. The limit applies to each invocation and not to their total. An unset
``timeout`` adds no limit. A Verilog ``$stop`` is an event of the
rank ``error`` and fails at the default threshold. A testbench that reports a failure must use
``$error`` or ``$fatal``. VHDL ``std.env.stop`` is accepted as completion.

GHDL and nvc keep the actual end time of the simulator. A stop whose observed time differs from the
requested ``stop_time`` fails, which matters for designs with sparse clock events. Xeda does not
rewrite the reported time to the request. NVC uses a passive VHPI helper for the end time, so a C++
compiler is needed when that helper must be built. NVC has no ``exit_severity`` setting: use
``fail_severity``. Icarus Verilog (``iverilog``) uses a VPI monitor for the end of the run, and a C compiler builds
it, except under cocotb. A Bluesim ``max_cycles`` passes only when the recorded cycle count
equals the request and the record has the end tick. CXXRTL links an exit
monitor and an RTL assertion hook into a C++ driver that the user owns. An observed driver exit 0
is valid evidence even when the simulated time is unknown, but missing records or abnormal exits
fail. CXXRTL rejects ``stop_time`` because the driver controls scheduling.

ModelSim batch runs require matching native observations of the end reason, the time and TESTSTATUS
from the checkpoint of this run and from a bounded runtime logfile. Compilation and loading
messages do not affect the runtime verdict. VHDL ``std.env.stop`` is accepted with native VHDL
break evidence, and Verilog ``$stop`` fails. A VHDL failure and a SystemVerilog fatal share the
native fatal rank. This contract was verified with ModelSim-Intel Starter 2020.1. Vivado 2024.2
verified the xsim behavior for completion, severity, a source-qualified VHDL stop and an absolute
``stop_time``, across prerun and runtime. The requested bound is measured against the actual
current time, and Xeda skips further execution after a finish or after the bound. The
``elab_debug`` setting must preserve source information. Disabling it explicitly is rejected,
because the evidence of a VHDL stop would otherwise be ambiguous.

VCS and Questa adapters are documentation-only and have not been verified against licensed real
tools. The flow ``vcs`` is experimental (see :doc:`stability`). They fail closed when native evidence is not recognizable. VCS quiet ``$finish(0)`` and VHDL
completion fail without a native finish diagnostic, and a UCLI time checkpoint alone does not prove
HDL completion. Questa requires the ModelSim-style owned runtime transcript and checkpoint. An
unrecognized native stop reason or missing source-qualified VHDL evidence fails. Do not treat their
coverage with synthetic tools as certification on real tools.

The accepted ``bsc_sim`` backends are Bluesim, Verilator, Icarus, ModelSim, Questa, VCS, vcsi and
xsim. The legacy engines ``cvc``, ``cver``, ``isim``, ``ncverilog`` and ``veriwell`` are rejected
before compilation, because they lack a certified evidence adapter. The real runtime evidence and
the builtin-task capability checks of Icarus remain mandatory gates of the Linux CI. They were not
run on macOS.

SDF annotation
--------------

``ghdl_sim``, ``modelsim``, ``vivado_sim`` and ``vivado_postsynth_sim`` annotate a netlist with
the SDF files of their ``sdf`` setting. The annotation needs the instance of the unit under test in
the testbench: ``sdf.root``, or else ``tb.uut``. These flows refuse an SDF file when neither is
set, naming both, before anything runs.

Waveforms
---------

Every simulator writes a waveform through its own mechanism: a run option, a script command or the
``$dumpfile`` of the HDL. Xeda never writes one itself. A simulator that cannot honor a waveform
setting refuses it when the run is planned, so no waveform setting is ignored.

All waveform settings read their value by one rule, on the command line and in a design file:

* ``true`` writes ``dump.<format>`` (``dump.vcd`` for ``vcd``, ``dump.vcd.gz`` for ``vcdgz``). This
  is also the name that the run writes when you give a location, which Xeda then delivers, so a
  location and ``true`` are the same run. For the ``saif`` of ``vivado_sim`` and
  ``vivado_postsynth_sim``, that name is ``outputs/<design>.saif``. ``verilator`` without cocotb
  accepts only ``true`` and no location, because the testbench names the file. On the command line,
  ``-s ghdl_sim.vcd=true`` and a YAML ``vcd: true`` are the same setting.
* ``false`` and an empty name write nothing.
* A name without an extension gets the extension of the format.
* The words that YAML 1.1 reads as a boolean (``yes``, ``no``, ``on``, ``off``, ``y``, ``n``,
  ``t`` and ``f``) are refused, as they are for a boolean setting. So is the text ``"true"`` or
  ``"false"`` (in quotes in a design file, or a ``str`` from Python), and ``true`` or ``false`` with
  spaces around it. Write ``true`` or a file name.
* Other text is a name. The setting that receives a name decides the format, and the name never
  does: Xeda refuses a name that ends in an extension of another format. A format can have several
  extensions (``.vcd.gz``, ``.vcdgz`` and ``.gz`` are compressed VCD). When the simulator has a
  setting for the other format, the message names it. For example, ``wave: x.vcd`` on ``ghdl_sim``
  says to use ``vcd``. Otherwise the message says which extension to use. A gzip name given to
  ``vcd`` on a simulator that writes plain VCD says to drop the ``.gz``.

A waveform setting is named after its format, so the same name means the same thing on every
simulator. The one exception is ``wave`` of ``ghdl_sim``, which writes GHW, the waveform format of
GHDL itself.

The shared ``vcd`` setting writes a VCD file. No simulator has a ``waveform`` setting; the error
says to use ``vcd``.

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Simulator
     - Waveform settings
   * - ``ghdl_sim``
     - ``vcd`` (plain VCD, ``--vcd``), ``vcdgz`` (gzip-compressed VCD, ``--vcdgz``), ``fst``
       (``--fst``) and ``wave`` (GHW, ``--wave``). Only one of the four may be set, and
       ``read_wave_opt`` needs one of them. The name never selects the option: ``vcd`` always
       writes plain VCD.
   * - ``iverilog``
     - ``vcd`` (``vvp -vcd``) and ``fst`` (``vvp -fst``). Only one of the two may be set. See the
       Icarus Verilog section below.
   * - ``nvc``
     - ``vcd`` (``--wave=<file> --format=vcd``) and ``fst`` (``--wave=<file>``). Only one of
       the two may be set. ``wave_include_glob``, ``wave_exclude_glob`` and ``wave_arrays`` apply
       to the waveform, and need one of the two unless they are set to their default values.
       ``wave`` and ``wave_format`` are errors: use ``fst``, or ``vcd`` for a VCD file.
   * - ``modelsim``
     - ``vcd``. ModelSim dumps nothing unless it is set.
   * - ``vivado_sim``, ``vivado_postsynth_sim``
     - ``vcd`` (with ``vcd_scope`` and ``vcd_level``) and ``saif``. ``saif`` records the activity of
       the instance ``tb.uut``, so the design must set ``tb.uut``. Planning fails without it. That
       includes ``vivado_postsynth_sim`` with ``timing_sim`` and every ``vivado_power`` request,
       which switch the activity on.
       ``prerun_time`` runs the simulation before the SAIF file is opened, so the activity and
       the duration of the SAIF file exclude that time. The VCD records from time 0.
   * - ``bsc_sim``
     - ``vcd``, on every backend. With the Verilator backend, a run whose driver wrote no
       ``dump.vcd`` fails.
   * - ``verilator``
     - ``vcd``, ``fst`` and ``saif``. See the Verilator section below.
   * - ``xezim``
     - ``vcd`` and ``fst``. ``vcd`` (``--wave``) needs ``$dumpvars`` and a ``$dumpfile`` of the same
       name in the testbench (``dump.vcd`` for ``true`` or a location), and a run that wrote no
       such file fails. The flow refuses ``vcd`` with cocotb. ``fst`` (``--fst``) needs neither and
       works with cocotb, and a run that wrote no FST file, because the design has no signal to
       dump, fails.
   * - ``vcs``
     - ``vpd``, ``fsdb`` and ``evcd``, only one at a time. ``vcd`` is refused: set ``vpd`` or
       ``fsdb`` with ``to_vcd`` to get a VCD file. ``vpd_size_limit`` needs ``vpd``, and
       ``fsdb_size_limit`` needs ``fsdb``.
   * - ``yosys_sim``
     - ``vcd`` is refused. The C++ driver of the design writes the waveform with
       ``cxxrtl::vcd_writer``.

Verilator
---------

The ``--main`` option of Verilator runs an HDL top, and hooks of Xeda in the Verilator runtime
record how the run ended. They set the ``sim.ended_by`` and ``sim.time`` result keys, among others.
The run passes when the testbench ends it with ``$finish`` and nothing reported reaches
``fail_severity`` (``warning``, ``error``, ``failure`` or ``fatal``; default ``error``). An event
queue that runs empty without a ``$finish`` fails (``sim.ended_by`` is ``drained``, and
``sim.time`` is absent), and ``timeout`` stops a run that does not end. Xeda also copies the output
of the model to ``sim.log`` in ``sim_dir``, except under cocotb, whose output goes straight to the
terminal.

Three drivers can run the model:

* Verilator's own main, by default. The ``main`` setting maps to ``--main``: it is true unless the
  testbench uses cocotb.
* The ``main`` or ``sc_main`` of the design itself, with ``main: false``. The hooks still record
  how it ended. The run passes when the main exits with status 0 and nothing reported reaches
  ``fail_severity``. A C++ source with ``main`` unset is a helper (for DPI, for example) and is
  linked into the model.
* The main of cocotb, when the testbench uses cocotb. The results of cocotb decide the run.
  ``main: true`` is an error with cocotb.

A report that ends the run is one event, and ``sim.ended_by`` names its cause: ``error`` for
``$error``, a failed assertion and ``$stop``, and ``fatal`` for ``$fatal`` and for the fatal errors
of Verilator itself.

The simulated top (``--top-module``) is ``tb.top`` of the testbench, or else ``rtl.top``. With
cocotb, it is the module that cocotb drives: ``tb.cocotb.toplevel``, or else ``rtl.top``. A design
with a Verilog or SystemVerilog testbench needs ``tb.top``. Without it, the flow refuses the
design, since it would simulate ``rtl.top``, which has no stimulus. With ``main: false``, the main
in C++ of the design runs the model and the flow needs no ``tb.top``, whatever HDL the testbench
also holds (a bound checker, for example). ``rtl.parameters`` apply only when the RTL top is the
simulated top, and ``tb.parameters`` always apply.

Waveforms follow the rules of Verilator itself. ``vcd``, ``fst`` and ``saif`` build the model with
that trace format (``--trace-vcd``, ``--trace-fst``, ``--trace-saif``), and only one may be set.
Without cocotb, Xeda writes no waveform. The testbench (or the main of the design) names and writes
the file with ``$dumpfile`` and ``$dumpvars``, in the run directory, which is the working directory
of the model. Set the format to ``true``, which is stored as ``dump.<format>`` (``dump.vcd`` for
``vcd``). That name is the only one accepted, and the testbench must call
``$dumpfile("dump.<format>")``. A run that wrote no ``dump.<format>`` fails and says so. Otherwise
it would pass with the file missing, or with data of the built format under another name. Every
other name and every location is an error before Verilator runs, because the testbench writes the
file and Xeda does not copy it. With cocotb, Xeda names the file (``--trace-file`` of cocotb):
``true`` writes ``dump.<format>`` (``dump.vcd`` for ``vcd``), and Xeda delivers a location. A
testbench that also calls ``$dumpvars`` under cocotb makes the file of cocotb nearly empty, because
the trace code of Verilator gives all changes to the first writer. The trace options
(``trace_underscore``, ``trace_structs``, ``trace_max_width`` and ``trace_max_array``) keep the
defaults of Verilator unless set.

Defaults and limits:

* ``optimize`` is ``true`` (``-O3``), ``false`` (no ``-O`` option, so Verilator uses its own
  default) or a level of ``0``, ``1``, ``2`` or ``3``. Write the level only: ``2``, not ``-O2``.
  Planning refuses any other value, an empty one included.
* ``random_init`` defaults to false, as in Verilator, and ``random_seed`` is used only with it.
  ``x_initial`` and ``x_assign`` default to ``"0"``.
* ``timing`` is on by default. It enables the ``--timing`` support of Verilator for delays and
  event controls, which needs a compiler with C++20 coroutine support. The C++ standard that
  Verilator requires takes precedence over a ``-std=`` flag in ``cflags``. Set ``timing: false`` to
  disable it. Verilator then ignores delays and warns with ``STMTDLY`` for a delay on a statement
  (``#10;``) and ``ASSIGNDLY`` for a delay on an assignment. Such a warning does not fail the run,
  unless ``warnings_fatal`` is set. A delay that Verilator ignores leaves no event to wait for, so a
  run without ``$finish`` drains at once and fails. It does not wait for ``timeout``.
* ``stop_time`` is an error in every mode, before anything runs. End the testbench with
  ``$finish``, or limit the run with ``timeout``.
* ``generate_systemc`` needs ``main: false`` and an ``sc_main`` of the design among its C++
  sources, because the ``--main`` option of Verilator generates a C++ main.
* Xeda refuses a run directory whose path has whitespace, before anything is created and when
  planning, because the GNU Make build of Verilator cannot work in such a directory. It refuses a
  ``sim_dir`` with whitespace for the same reason, since the model is built there. Use a run root
  and a ``sim_dir`` without whitespace (``--run-root``).
* Verilator 5.048 or newer is required. A ``$finish`` in a ``final`` block does not end a run that
  drained: the run fails, as it does without the block. Because the model runs under the main of
  Verilator, ``--coverage`` in ``compile_args`` writes ``coverage.dat``, and VPI start-up routines
  run with ``vpi: true``. ``bsc_sim`` with Verilator needs 5.044 or newer.
* Before the model runs, Xeda removes a file or link that is left at the name of the coverage file
  in the run directory (``coverage.dat``, or the name that ``+verilator+coverage+file+`` gives), so
  the model never writes through a link. The flow refuses a coverage name that is a directory, that
  has ``..`` in it, or that goes through a link leading out of the run directory. A full path
  outside the run directory is left as it is. In a directory that no launcher chose (a flow built
  directly), the flow deletes nothing and refuses a link at that name.

Icarus Verilog
--------------

``iverilog`` compiles the design with ``iverilog`` and runs it with ``vvp``. It needs Icarus
Verilog 13.0 or newer. Without cocotb, it also needs a C compiler and the VPI headers of Icarus
Verilog: Xeda builds a small VPI monitor that records how the run ended (``xeda_end.json``). The
run passes when ``$finish`` or the requested ``stop_time`` ends it and nothing reported reaches
``fail_severity``. These ends fail:

* A drained event queue (``sim.ended_by`` is ``unknown``) and ``$stop``.
* ``$fatal`` (``sim.ended_by`` is ``fatal``, and the exit status of ``vvp`` is nonzero).
* ``$error`` and a failed assertion, which are events of the rank ``error``. A ``$warning`` fails
  only with ``fail_severity: warning``.

``stop_time`` ends a run at that time (``sim.ended_by`` is ``stop_time``), which the monitor
enforces, since ``vvp`` has no such option. Xeda copies the output of ``vvp`` to ``sim.log``,
except under cocotb. With cocotb, the results of cocotb decide the run, the monitor does not run,
and ``stop_time`` is an error when planned.

The simulated tops are ``tb.top``, or else ``rtl.top``. With cocotb, the top is the module that
cocotb drives: ``tb.cocotb.toplevel``, or else ``rtl.top``. Parameters go to the first simulated
top with ``-P<top>.<name>=<value>``. ``rtl.parameters`` apply only when the RTL top is that top,
and ``tb.parameters`` always apply. Text is a string, unless it is a sized literal such as
``8'hff``, so ``"1+2"`` is a string and not the number 3. A boolean is 1 or 0. Icarus Verilog
sets only a parameter of a top module: a dotted name is an error, and the testbench must use
``defparam`` for a deeper instance. A define without a value (``X: null``) is an empty macro.

Other points:

* ``language.verilog.standard`` selects the ``-g`` generation: ``1995``, ``2001``,
  ``2001-noconfig``, ``2005``, ``2005-sv``, ``2009`` or ``2012`` (the default). Another value is an
  error.
* ``time_unit`` and ``time_resolution`` give the time scale of a module with no ``timescale``
  directive (default ``1 ns`` and ``1 ps``). A directive in a source wins. The resolution may not
  be longer than the unit.
* ``include_dirs``, ``verilog_libs`` (``-l``), ``lib_paths`` (``-y``) and ``vpi_modules`` (``-m``)
  take a relative path as relative to the design root. ``plusargs`` start with ``+``. ``specify``
  honors specify blocks (``-gspecify``), which Icarus Verilog omits otherwise.
* ``compile_flags`` may not hold ``-o``, ``-s`` or a ``-g`` generation, and ``run_flags`` may not
  hold ``-s``, because a setting owns each of them.
* ``vcd`` and ``fst`` select the waveform format, and only one may be set. Without cocotb, the
  testbench writes the file with ``$dumpfile`` and ``$dumpvars``. Set the format to ``true``
  (stored as ``dump.vcd`` or ``dump.fst``, the only names accepted). A run that wrote no such file
  fails and says so. With cocotb, Xeda adds a root module that dumps the simulation, and the value
  names the file.

xezim
-----

``xezim`` compiles and simulates Verilog and SystemVerilog in one process. The flow needs
``xezim`` 0.11.7 built from a Git checkout of main at commit 6b5a603d (2026-12-04) or later, or
a later release. The 0.11.7 release tag is refused: it reports a ``$stop`` as a ``$finish``. A
build of 0.11.7 that gives no commit date in ``xezim -V`` is refused too. Upstream ships no
binaries: build ``xezim`` from source with Cargo and put it on ``PATH``. The flow supports
cocotb, UVM, SDF annotation, code coverage and the ``vcd`` and ``fst`` waveforms. The flow is
experimental (see :doc:`stability`).

* A run passes on the end line that ``xezim`` writes in this run, and on its diagnostics. The
  line comes after all output of the design, so output of the design cannot stand in for it.
  ``** Fatal`` and ``UVM_FATAL`` end the run with ``sim.ended_by`` ``fatal``. ``** Error``,
  ``UVM_ERROR``, ``[xezim][error]`` and a ``let`` error count as errors. So do the lines
  ``Error: cannot save`` and ``Error: cannot restart from`` of a checkpoint: they are error events
  that fail the run at the default ``fail_severity`` (``error``), and ``fail_severity`` applies to
  them. ``[xezim][fatal]`` is a fatal event like ``** Fatal``. ``** Warning`` and
  ``UVM_WARNING`` count as warnings, and so do ``[xezim][warning]`` and ``[WARN]`` during the
  simulation, except the warning that the default phase timeout of UVM prints on every UVM run.
  So a failed assertion, an ``illegal_bins`` hit, a timing violation and a failed UVM test fail at
  the default ``fail_severity``, although ``xezim`` exits with status 0 for these. A line
  that a testbench prints in one of these forms counts too. A plain ``Error:`` line does not.
* A Verilog ``$stop`` fails the run, as on the other simulators. ``xezim`` ends it with its own
  closing line and exit status 1, and the error message says that the testbench called ``$stop``.
  A testbench ends a run with ``$finish``, and reports a failure with ``$error`` or ``$fatal``, or
  a UVM error or fatal report.
* ``xezim`` ignores an option that it does not know and prints ``Warning: unknown flag``. Xeda
  rejects an otherwise passing run for that line, whatever ``fail_severity`` is and also with
  cocotb. Fix ``xezim_flags``. A failed ``--restore`` makes ``xezim`` exit with status 1.
* A run that a signal stops fails: ``xezim`` exits with status 130 (SIGINT) or 143 (SIGTERM).
* ``plusargs`` are the ``+NAME`` and ``+NAME=VALUE`` arguments that ``$test$plusargs`` and
  ``$value$plusargs`` read. Xeda puts them after the sources. ``random_seed`` sets ``+seed``.
* A C or C++ design source (extensions ``.c``, ``.C``, ``.cc``, ``.cpp``, ``.cxx`` and ``.c++``)
  goes to ``xezim`` on its command line, which compiles it for DPI. Planning refuses another
  extension for a source of type ``C`` or ``Cpp``. A generated source has no file name at
  planning, so Xeda checks its extension after the generator runs, and the run fails there. ``-CFLAGS`` and ``-LDFLAGS`` in
  ``xezim_flags`` add compiler and linker arguments. ``xezim`` caches the build, and Xeda sets
  ``XEZIM_CACHE_DIR`` so that the cache lies in the run directory (``xezim_cache``) and nothing
  is written below the home directory of the user.
* ``fst_scope`` limits the FST dump to the signals below the given hierarchical names (it needs
  ``fst``). ``wave_suppress`` leaves signals out of the VCD and FST dumps: a bare name is a
  module definition, and a dotted name is a hierarchical path (it needs ``fst`` or ``vcd``).
* ``save_at`` saves a checkpoint at the end of the last time slot at or before that time, and the
  run goes on. The file is ``checkpoint.ckpt`` in the run directory, and the artifact
  ``checkpoint`` names it. A run that ends before it saves fails. ``restore`` starts a run from a
  checkpoint file, which must lie outside the run directory of the flow: Xeda empties and rewrites
  that directory, so copy the checkpoint next to the design first. A checkpoint is valid only for
  the same design and the same ``xezim`` build.
  A change of the file makes the run stale.
* ``stop_time`` must be a positive whole number of nanoseconds. Planning refuses any other value.
  Without ``stop_time``, the flow lifts the default limit of 100 ms of simulated time, and a run
  ends at the finish of the testbench.
* ``random_seed`` defaults to 1, so a run repeats. ``random`` draws a new seed on every run, and
  such a flow always runs.
* ``uvm: true`` adds the UVM library that the environment variable ``XEZIM_UVM_DIR`` names.
  ``XEZIM_UVM_VERSION`` picks a release of a checkout that holds several. Xeda tracks these two
  values, not the files of the library, so an edit in place does not make a run stale.
* ``sdf_file`` and ``sdf_type`` annotate delays. ``xezim`` has no SDF region, so each ``INSTANCE``
  in the SDF file is a dotted path from the simulation top, such as ``uut.u1``. A run that
  annotates no signal fails.
* cocotb uses the stock VPI library of cocotb. As on every simulator, the results of cocotb decide
  such a run, so these lines do not affect it. ``vcd`` is refused with cocotb: use ``fst``.
* ``code_coverage`` selects ``stmt``, ``branch`` and ``toggle``. The results are
  ``coverage.statement``, ``coverage.branch`` and ``coverage.toggle``. Each one is a ratio from 0
  to 1. The artifact ``coverage`` holds the details.
* ``xezim_flags`` passes other options. A flow-owned option there is refused at planning, and the
  message names the setting to use. ``-xezim_env`` is refused too: the ``XEZIM_*`` variables that
  it sets are not part of the identity of a run.

Writing a new flow
==================

A new simulator flow must inherit ``SimFlow`` and translate the records of the current run of that
simulator into ``SimEvidence`` for the shared ``judge_evidence`` verdict. Add its accepted backend
to the behavioral oracle, and test positive completion, silent and drained failure, severity,
requested limits, timeout, and stale or malformed evidence. Never add an exemption for an exit
status alone.

Concrete flows live in ``src/xeda/_internal/flows/<tool>/``. A flow subclasses one of ``Flow``,
``SimFlow``, ``SynthFlow``, ``FpgaSynthFlow`` or ``AsicSynthFlow`` and implements:

``init()`` (optional)
    Runs after construction, once the settings and the design are known. It is separate from
    ``__init__``, so a flow can prepare itself from its effective settings. It adds no producer and
    reads no input: a flow declares the inputs it reads (``Flow.Inputs``), and the launcher runs
    their producers before ``run()``.

``run()``
    Generates scripts (Jinja2 templates in a ``templates/`` directory next to the flow module) and
    invokes the tools.

``parse_reports()`` (optional)
    Fills ``self.results``. Helpers: ``parse_report_regex()``, ``parse_regex()`` and
    ``parse_xml()``.

A flow refuses what its settings and the design alone rule out in two class methods that planning,
``--remote`` and ``xeda dse`` call: ``check_settings_supported(cls, settings)`` and
``check_design_supported(cls, design, settings=None)``. Neither starts a tool or reads a file that
the design does not list. An override calls ``super()`` first. A refusal that needs the run itself
(a tool on ``PATH``, an installed database, the inputs that a producer handed over) stays in
``init()`` or ``prepare_inputs()``. A flow that is built directly, without a launcher, is checked
only if its own code calls the two methods, as ``ghdl_sim`` does in ``init()``. Call them at the
start of the ``init()`` of a new flow.

A simulator that needs no ``tb.top`` for some designs overrides
``runs_without_testbench_top(cls, design, settings=None)``. Both methods take the settings of the
flow as an optional second argument, which every launch passes. An override with the signature
that takes the design alone fails with a ``TypeError`` when the launch is planned: add the
argument.

Registration is automatic. ``Flow.__init_subclass__`` derives the flow name from the class name
(``VivadoSynth`` -> ``vivado_synth``) and registers it. That name is the only spelling of the flow.
Add the class to both the import list and ``__all__`` in
``src/xeda/_internal/flows/__init__.py``, so that Xeda ships it and users can discover it. Then run
``python tools/generate_flow_catalog.py`` and commit the updated
``src/xeda/_internal/flow_catalog.json``. Shell completion reads that file. Run the same command again after you change the
inputs, the outputs, the settings models, or the ``action_reason`` of a flow. The catalog includes
nested setting paths and finite value choices derived from the settings
models. Do not add setting names to the catalog by hand.

The test suite enforces two things that a new flow owes its users:

* a docstring of its own, which ``xeda list-flows`` shows
* a ``description=`` on every settings field, and a ``results_description`` that describes the metrics
  the flow reports, each as a ``MetricSpec`` with a type and a unit (or ``results_description = {}``
  if it reports none)
