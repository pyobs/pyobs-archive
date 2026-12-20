moment().format();

function escapeHtml(value) {
    return $('<div>').text(value).html();
}

const Utils = {
    isNumeric: function isNumeric(number) {
        return !isNaN(parseFloat(number) && isFinite(number));
    },

    sexagesimalRaToDecimal: function sexagesimalRaToDecimal(ra) {
        // algorithm: ra_decimal = 15 * ( hh + mm/60 + ss/(60 * 60) )
        /*                 (    hh     ):(     mm            ):  (   ss  ) */
        var m = ra.match('^([0-9]?[0-9]):([0-5]?[0-9][.0-9]*):?([.0-9]+)?$');
        if (m) {
            var hh = parseInt(m[1], 10);
            var mm = parseFloat(m[2]);
            var ss = m[3] ? parseFloat(m[3]) : 0.0;
            if (hh >= 0 && hh <= 23 && mm >= 0 && mm < 60 && ss >= 0 && ss < 60) {
                ra = (15.0 * (hh + mm / 60.0 + ss / 3600.0)).toFixed(10);
            }
        }
        return ra;
    },

    sexagesimalDecToDecimal: function sexagesimalDecToDecimal(dec) {
        // algorithm: dec_decimal = sign * ( dd + mm/60 + ss/(60 * 60) )
        /*                  ( +/-   ) (    dd     ):(     mm            ): (   ss   ) */
        var m = dec.match('^([+-])?([0-9]?[0-9]):([0-5]?[0-9][.0-9]*):?([.0-9]+)?$');
        if (m) {
            var sign = m[1] === '-' ? -1 : 1;
            var dd = parseInt(m[2], 10);
            var mm = parseFloat(m[3]);
            var ss = m[4] ? parseFloat(m[4]) : 0.0;
            if (dd >= 0 && dd <= 90 && mm >= 0 && mm <= 59 && ss >= 0 && ss <= 59) {
                dec = (sign * (dd + mm / 60.0 + ss / 3600.0)).toFixed(10);
            }
        }
        return dec;
    }
};

function setRequestHeader(xhr) {
    if (localStorage.getItem('token')) {
        xhr.setRequestHeader('Authorization', 'Bearer ' + localStorage.getItem('token'));
    }
}

$(function () {
    // Animate loader off screen
    $(".loading").fadeOut("slow");
    let initializing = true;

    $.ajaxPrefilter(function (options, originalOptions, jqXHR) {
        setRequestHeader(jqXHR);
    });

    // no url here: the list is only requested once the filters have been filled, see below
    $('#table').bootstrapTable({
        ajaxOptions: {
            beforeSend: function (xhr) {
                setRequestHeader(xhr);
            }
        },
        onLoadSuccess: function() {
            // update download search button
            let downloadSearchBtn = $('#downloadSearchBtn');
            let rows = this.totalRows;
            downloadSearchBtn.html('Download all (' + rows + ')');
            downloadSearchBtn.attr('href', 'frames/zip?q=a' + buildQueryParms());
        },
        onCheck: on_check,
        onUncheck: on_check,
        onCheckAll: on_check,
        onUncheckAll: on_check,
        totalField: 'count',
        dataField: 'results',
        pagination: true,
        sidePagination: 'server',
        pageSize: 25,
        pageList: [10, 25, 50, 100, 250, 500],
        sortName: 'DATE_OBS',
        sortOrder: 'desc',
        showRefresh: true,
        iconsPrefix: 'bi',
        icons: {
            refresh: 'bi-arrow-clockwise',
            columns: 'bi-list-columns',
            detailOpen: 'bi-plus',
            detailClose: 'bi-dash',
            export: 'bi-download'
        },
        showColumns: true,
        queryParams: queryParams,
        toolbar: '#toolbar',
        detailView: true,
        showExport: true,
        clickToSelect: true,
        detailFormatter: detailFormatter,
        columns: [{
            checkbox: true
        }, {
            field: 'basename',
            title: 'Name',
            sortable: true,
            formatter: function (value, row) {
                let url = '/frames/' + row.id + '/download/';
                return '<a href="' + url + '">' + value + '.fits.fz</a>' + validityBadge(row);
            }
        }, {
            field: 'DATE_OBS',
            title: 'Time',
            sortable: true,
        }, {
            field: 'OBJECT',
            title: 'Object',
            sortable: true,
        }, {
            field: 'OBSTYPE',
            title: 'Type',
            sortable: true,
        }, {
            field: 'binning',
            title: 'Bin',
            sortable: true,
        }, {
            field: 'FILTER',
            title: 'Filter',
            sortable: true,
        }, {
            field: 'EXPTIME',
            title: 'ExpTime',
            sortable: true
        }, {
            field: 'RLEVEL',
            title: 'R.level',
            sortable: true
        }]
    });

    // bootstrap-table still emits data-toggle="dropdown" (Bootstrap 3/4); Bootstrap 5 needs data-bs-toggle
    $('.fixed-table-toolbar').find('[data-toggle="dropdown"]').attr('data-bs-toggle', 'dropdown');

    // same query again, so reload without the loading box
    $('.fixed-table-toolbar').find('button[name="refresh"]').off('click').on('click', function () {
        $('#table').bootstrapTable('refresh', {silent: true});
    });

    $('#table').bootstrapTable('showLoading');

    function loadTable() {
        $('#table').bootstrapTable('refresh', {url: '/frames/'});
    }

    function on_check() {

        // update download button, counting selections across the main table and any expanded detail tables
        let downloadBtn = $('#downloadBtn');
        var rows = 0;
        $('table.image-data').each(function () {
            rows += $(this).bootstrapTable('getSelections').length;
        });
        downloadBtn.html('Download selected (' + rows + ')');
    }

    $('#daterange').daterangepicker({
        'locale': {
            'format': 'YYYY-MM-DD HH:mm'
        },
        'timePicker': true,
        'timePicker24Hour': true,
        'timePickerIncrement': 10,
        'ranges': {
            'This Year': [moment.utc().startOf('year'), moment.utc().endOf('year')],
            'Last Year': [moment.utc().subtract(1, 'year').startOf('year'), moment.utc().subtract(1, 'year').endOf('year')],
            'All Time': [moment('2000-01-01'), moment.utc().endOf('day').add(1, 'days')],
            'Today': [moment.utc().startOf('day'), moment.utc().endOf('day')],
            'Yesterday': [moment.utc().startOf('day').subtract(1, 'days'), moment.utc().endOf('day').subtract(1, 'days')],
            'Last 7 Days': [moment.utc().startOf('day').subtract(6, 'days'), moment.utc().endOf('day')],
            'Last 30 Days': [moment.utc().startOf('day').subtract(29, 'days'), moment.utc().endOf('day')]
        }
    }, setDateRange);

    function setDateRange(start, end) {
        $('#date-start').html(start.format('YYYY-MM-DD HH:mm'));
        $('#date-end').html(end.format('YYYY-MM-DD HH:mm'));
        refreshTable();
    }

    $('#night').daterangepicker({
        singleDatePicker: true,
        showDropdowns: true,
        autoUpdateInput: false
    }, function (start, end) {
        $('#night').val(start.format('YYYY-MM-DD'));
        refreshTable();
    });

    function queryParams(params) {
        params.IMAGETYPE = $("#imagetype").val();
        params.binning = $('#binning').val();
        params.SITE = $('#site').val();
        params.TELESCOPE = $('#telescope').val();
        params.INSTRUMENT = $('#instrument').val();
        params.FILTER = $('#filter').val();
        params.valid = $('#valid').val();
        params.RLEVEL = $('#rlevel').val();
        params.EXPTIME = $('#exptime').val();
        params.OBJECT = $('#object').val();
        params.RA = Utils.sexagesimalRaToDecimal($('#ra').val());
        params.DEC = Utils.sexagesimalDecToDecimal($('#dec').val());
        params.basename = $('#basename').val();
        params.night = $('#night').val();
        params.start = $('#date-start').html();
        params.end = $('#date-end').html();
        params.REQNUM = $('#reqnum').val();
        params.OBSNUM = $('#obsnum').val();
        return params;
    }

    function buildQueryParms() {
        let params = queryParams({});
        let output = '';
        for (let filter in params) {
            output += '&' + filter + '=' + encodeURIComponent(params[filter]);
        }
        return output;
    }

    function detailFormatter(index, row, $detail) {
        $.getJSON('/frames/' + row.id + '/related/', function (data) {
            // build HTML
            let div = $detail.html(`
              <div class="row">
                <div class="col-md-8">
                  <div class="alert alert-warning py-1 invalid-inputs d-none">
                    Made with at least one frame that is marked invalid.
                  </div>
                  <h4>Calibration and Catalog Frames</h4>
                  <table class="table table-sm image-data related-frames"></table>
                  <div class="used-in d-none">
                    <h4></h4>
                    <table class="table table-sm image-data"></table>
                  </div>
                </div>
                <div class="col-md-4 text-center">
                  <button class="btn btn-outline-primary btn-sm btn-block fits-headers">FITS headers</button>
                  <img src="/static/img/ajax-loader.gif" alt="Thumbnail" />
                </div>
              </div>
            `);

            // warn, if this frame was made from an invalid one
            div.find('.invalid-inputs').toggleClass('d-none', data.every(function (f) {
                return f.valid;
            }));

            // get table and create it
            frameTable(div.find('.related-frames'), data);

            // frames made from this one
            $.getJSON('/frames/' + row.id + '/used_in/', function (used) {
                if (used.length === 0)
                    return;
                let section = div.find('.used-in').removeClass('d-none');
                section.find('h4').text('Used in ' + used.length + (used.length === 1 ? ' frame' : ' frames'));
                frameTable(section.find('table'), used);
            });

            // mark this frame
            if ($('#invalidBtn').length) {
                let button = $('<button type="button" class="btn btn-sm btn-block ms-2"></button>')
                    .addClass(row.valid ? 'btn-outline-danger' : 'btn-outline-secondary')
                    .text(row.valid ? 'Mark invalid' : 'Mark valid')
                    .click(function () {
                        setValidity([row], !row.valid);
                    });
                div.find('.fits-headers').after(button);
            }

            // image
            div.find('img').attr('src', '/frames/' + row.id + '/preview/');

            // click on button
            div.find('.fits-headers').click(function () {
                $.getJSON('/frames/' + row.id + '/headers/', function (data) {
                    // build table
                    let table = '<table class="table">';
                    for (let i = 0; i < data.results.length; i++) {
                        table += '<tr><th>' + escapeHtml(data.results[i].key) + '</th><td>' + escapeHtml(data.results[i].value) + '</td></tr>';
                    }
                    table += '</table>';

                    // show modal window
                    $('#headerModalBody').html(table);
                    bootstrap.Modal.getOrCreateInstance('#headerModal').show();
                });
            });
        });
    }

    function validityBadge(row) {
        if (row.valid)
            return '';
        return ' <span class="badge bg-danger">invalid: ' + escapeHtml(row.invalid_reason) + '</span>';
    }

    function frameTable(table, data) {
        table.bootstrapTable({
            columns: [
                {
                    checkbox: true
                }, {
                    field: 'basename',
                    title: 'Name',
                    sortable: true,
                    formatter: function (value, row) {
                        return escapeHtml(value) + validityBadge(row);
                    }
                }, {
                    field: 'OBSTYPE',
                    title: 'Type',
                    sortable: true,
                }
            ],
            data: data,
            clickToSelect: true,
            checkBoxHeader: true,
            onCheck: on_check,
            onUncheck: on_check,
            onCheckAll: on_check,
            onUncheckAll: on_check
        });
    }

    function selectedFrames() {
        // selections of the main table and of all expanded detail tables, each frame only once
        let frames = new Map();
        $('table.image-data').each(function () {
            $(this).bootstrapTable('getSelections').forEach(function (row) {
                frames.set(row.id, row);
            });
        });
        return Array.from(frames.values());
    }

    function setValidity(frames, valid) {
        if (frames.length === 0)
            return;

        // list the names, since checked frames in detail tables count, too
        let names = frames.slice(0, 20).map(function (f) {
            return f.basename;
        }).join('\n');
        if (frames.length > 20)
            names += '\n... and ' + (frames.length - 20) + ' more';
        let question = 'Mark ' + frames.length + ' frame(s) as ' + (valid ? 'valid' : 'invalid') + '?\n\n' + names;

        let reason = '';
        if (valid) {
            if (!window.confirm(question))
                return;
        } else {
            reason = window.prompt(question + '\n\nReason:');
            if (reason === null || reason.trim() === '')
                return;
        }

        $.ajax({
            url: '/frames/validity/',
            method: 'POST',
            contentType: 'application/json',
            headers: {'X-CSRFToken': $('#zip-form').find('input[name=csrfmiddlewaretoken]').val()},
            data: JSON.stringify({
                ids: frames.map(function (f) {
                    return f.id;
                }),
                valid: valid,
                reason: reason.trim()
            })
        }).done(function () {
            $('#table').bootstrapTable('refresh', {silent: true});
            $('#downloadBtn').html('Download selected');
        }).fail(function (xhr) {
            window.alert('Could not change frames: ' + ((xhr.responseJSON || {}).detail || xhr.status));
        });
    }

    $('#invalidBtn').on('click', function () {
        setValidity(selectedFrames(), false);
    });

    $('#validBtn').on('click', function () {
        setValidity(selectedFrames(), true);
    });

    $('#valid').change(function () {
        refreshTable();
    });

    function setOptions(select, options) {
        select.change(function () {
            refreshTable();
        });
        select.append($("<option />").val('ALL').text('ALL'));
        $.each(options, function (i) {
            let t = options[i];
            select.append($("<option />").val(t).text(t));
        });
    }

    function refreshTable() {
        if (initializing)
            return;

        if ($('#table').bootstrapTable('getData').length > 0) {
            $('#table').bootstrapTable('selectPage', 1);
        } else {
            $('#table').bootstrapTable('refresh');
        }
        history.pushState({}, '', '?q=a' + buildQueryParms());
    }

    $('.keyup').typeWatch({
        callback: function callback() {
            refreshTable();
        },
        wait: 500,
        highlight: true,
        captureLength: 1
    });

    if (localStorage.getItem('token') !== null) {
        $('#login-form').hide();
        $('#logout').show();
    }

    // get options
    $.getJSON('/frames/aggregate/?valid=all', function (data) {
        // set options
        setOptions($('#imagetype'), data.imagetypes);
        setOptions($('#binning'), data.binnings);
        setOptions($('#site'), data.sites);
        setOptions($('#telescope'), data.telescopes);
        setOptions($('#instrument'), data.instruments);
        setOptions($('#filter'), data.filters);
        setOptions($('#rlevel'), ['0', '1']);

        // set values from url
        let params = new URLSearchParams(window.location.search);

        // text values
        ['night', 'basename', 'OBJECT', 'EXPTIME', 'RA', 'DEC', 'REQNUM', 'OBSNUM'].forEach(function (filter) {
            $('#' + filter.toLowerCase()).val(params.has(filter) ? params.get(filter) : '');
        });

        // combo boxes
        ['binning', 'IMAGETYPE', 'RLEVEL', 'SITE', 'TELESCOPE', 'INSTRUMENT', 'FILTER'].forEach(function (filter) {
            $('#' + filter.toLowerCase()).val(params.has(filter) ? params.get(filter) : 'ALL');
        });

        $('#valid').val(params.has('valid') ? params.get('valid') : 'all');

        // date range
        if (params.has('start') && params.has('end')) {
            setDateRange(moment.utc(params.get('start')), moment.utc(params.get('end')));
        } else {
            setDateRange(moment.utc().startOf('year'), moment.utc().endOf('year'));
        }
        //setDateRange(moment.utc().startOf('year'), moment.utc().endOf('year'));

        //$('#basename').val(params.has('basename') ? params.get('basename') : '');
        //$('#object').val(params.has('OBJECT') ? params.get('OBJECT') : '');
        //$('#binning').val(params.has('binning') ? params.get('binning') : '');

        // load data, replacing the history entry instead of adding one
        initializing = false;
        history.replaceState({}, '', '?q=a' + buildQueryParms());
        loadTable();
    }).fail(loadTable);

    $('#reset').click(function () {
        // reset all
        ['night', 'basename', 'OBJECT', 'EXPTIME', 'RA', 'DEC', 'REQNUM', 'OBSNUM'].forEach(function (filter) {
            $('#' + filter.toLowerCase()).val('');
        });
        ['binning', 'IMAGETYPE', 'RLEVEL', 'SITE', 'TELESCOPE', 'INSTRUMENT', 'FILTER'].forEach(function (filter) {
            $('#' + filter.toLowerCase()).val('ALL');
        });
        $('#valid').val('all');
        setDateRange(moment.utc().startOf('year'), moment.utc().endOf('year'));
    });

    function zipDownload() {
        // loop all data tables and collect frames
        let frames = [];
        $('table.image-data').each(function () {
            // get selected frames
            let selections = $(this).bootstrapTable('getSelections');

            // add them to list
            for (let i = 0; i < selections.length; i++) {
                frames.push(selections[i].id);
            }
        });

        if (frames.length > 0) {
            let token = $("#zip-form").find('input[name=csrfmiddlewaretoken]').val()
            $.fileDownload('/frames/zip/', {
                httpMethod: 'POST',
                data: {'frame_ids': frames, csrfmiddlewaretoken: token}
            });
        }
    }

    $('#downloadBtn').on('click', function () {
        zipDownload();
    });

    function lookup() {
        var name = $('#location').val();
        $.getJSON('https://simbad2k.lco.global/' + name, function (data) {
            $('#ra').val(data.ra.replace(/\ /g, ':'));
            $('#dec').val(data.dec.replace(/\ /g, ':'));
            refreshTable();
        });
    }

    $('#lookup-btn').click(function () {
        lookup();
    });
});
