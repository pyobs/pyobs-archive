import io
import json
import os
import logging
import datetime
import math
import time

import numpy as np
import zipstream
from astropy.table import Table
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse, Http404
from astropy.io import fits
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils.cache import get_conditional_response
from rest_framework.decorators import permission_classes, api_view
from rest_framework.exceptions import ParseError
from rest_framework.permissions import IsAdminUser, IsAuthenticated

from pyobs_archive.api.models import Frame
from pyobs_archive.api.permissions import can_access_frame, filter_accessible_frames, frame_access_q
from pyobs_archive.api.utils import fitssec

log = logging.getLogger(__name__)

# width of previews in pixels
PREVIEW_SIZE = 200
PREVIEW_MIN_SIZE = 16
PREVIEW_MAX_SIZE = 1600


def _frame(request, frame_id):
    # get frame
    try:
        frame = Frame.objects.get(id=frame_id)
    except Frame.DoesNotExist:
        raise Http404()

    # access control: answer 404 (not 403) for frames the user can't see, so existence of
    # private frames isn't leaked (plan D8)
    if settings.PROJECT_ACCESS_CONTROL and not can_access_frame(request.user, frame):
        raise Http404()

    # build filename
    root = settings.ARCHIVE_ROOT
    filename = os.path.join(root, frame.path, frame.basename + '.fits.fz')

    # return both
    return frame, filename


@api_view(['POST'])
@permission_classes([IsAdminUser])
def create_view(request):
    # loop all incoming files
    filenames = []
    errors = []
    log.info(f"Received {len(request.FILES)} new file(s).")
    for key in request.FILES:
        try:
            # ingest frame
            name = Frame.ingest(request.FILES[key])
            filenames.append(name)
        except Exception as e:
            log.exception('Could not add image.')
            errors.append(str(e))

    # response
    res = {'created': len(filenames), 'filenames': filenames}
    if errors:
        res['errors'] = list(set(errors))
    return JsonResponse(res)


@api_view(['DELETE'])
@permission_classes([IsAdminUser])
def delete_view(request, frame_id):
    # get frame and filename
    frame, filename = _frame(request, frame_id)

    # delete file
    os.remove(filename)

    # delete DB entry
    frame.delete()

    # finished
    return HttpResponse()


def sort_frames(data, request):
    # only allow sorting by an actual field on the model, otherwise order_by() raises an
    # uncaught FieldError
    valid_fields = {f.name for f in Frame._meta.get_fields()}
    sort = request.GET.get('sort', default='DATE_OBS')
    order = request.GET.get('order', default='asc')
    if sort not in valid_fields:
        raise ParseError('Invalid value for sort.')
    if order not in ('asc', 'desc'):
        raise ParseError('Invalid value for order.')
    sort_string = ('' if order == 'asc' else '-') + sort
    return data.order_by(sort_string, 'id')


def filter_frames(data, request):
    # invalid frames are left out unless asked for, so that clients which don't know about the flag skip them, too
    f = request.GET.get('valid', 'true').lower()
    if f not in ['true', 'false', 'all']:
        raise ParseError('Invalid value for valid.')
    if f != 'all':
        data = data.filter(valid=f == 'true')

    # filter
    f = request.GET.get('IMAGETYPE', 'ALL')
    if f not in ['', 'ALL']:
        data = data.filter(IMAGETYP=f)
    f = request.GET.get('binning', 'ALL')
    if f not in ['', 'ALL']:
        b = f.split('x')
        data = data.filter(XBINNING=float(b[0]), YBINNING=float(b[1]))
    f = request.GET.get('SITE', 'ALL')
    if f not in ['', 'ALL']:
        data = data.filter(SITEID=f)
    f = request.GET.get('TELESCOPE', 'ALL')
    if f not in ['', 'ALL']:
        data = data.filter(TELID=f)
    f = request.GET.get('INSTRUMENT', 'ALL')
    if f not in ['', 'ALL']:
        data = data.filter(INSTRUME=f)
    f = request.GET.get('FILTER', 'ALL')
    if f not in ['', 'ALL']:
        if f == 'None':
            f = None
        data = data.filter(FILTER=f)
    f = request.GET.get('RLEVEL', 'ALL')
    if f not in ['', 'ALL']:
        data = data.filter(RLEVEL=int(f))
    f = request.GET.get('OBJECT', '').strip()
    if f != '':
        data = data.filter(OBJECT__icontains=f)
    f = request.GET.get('EXPTIME', '').strip()
    if f != '':
        data = data.filter(EXPTIME__gte=float(f))
    f = request.GET.get('night', '').strip()
    if f != '':
        data = data.filter(night=f)
    f = request.GET.get('basename', '').strip()
    if f != '':
        data = data.filter(basename__icontains=f)
    f = request.GET.get('REQNUM', '').strip()
    if f != '':
        data = data.filter(REQNUM=f)
    f = request.GET.get('OBSNUM', '').strip()
    if f != '':
        data = data.filter(OBSNUM=f)

    # date
    start = request.GET.get('start', '').strip()
    if len(start) > 0:
        data = data.filter(DATE_OBS__gte=start)
    end = request.GET.get('end', '').strip()
    if len(end) > 0:
        data = data.filter(DATE_OBS__lte=end)

    # position
    ra, dec = request.GET.get('RA', '').strip(), request.GET.get('DEC', '').strip()
    if ra != '' and dec != '':
        # calculate vector
        ra = math.radians(float(ra))
        dec = math.radians(float(dec))
        vec_x = math.cos(dec) * math.cos(ra)
        vec_y = math.cos(dec) * math.sin(ra)
        vec_z = math.sin(dec)

        # calculate dist
        data = data.annotate(dist=(vec_x - F('vec_x')) ** 2 + (vec_y - F('vec_y')) ** 2 + (vec_z - F('vec_z')) ** 2)

        # apply filter (10' squared = 0.02778 (deg²)
        data = data.filter(dist__lte=0.02778)

    # finished
    return data


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def frames_view(request):
    # get offset and limit
    try:
        offset = int(request.GET.get('offset', default=0))
        limit = int(request.GET.get('limit', default=1000))
    except ValueError:
        raise ParseError('Invalid values for offset/limit.')

    # limit to 1000
    limit = max(0, min(limit, 1000))
    offset = max(0, offset)

    # get response, sorted
    data = sort_frames(Frame.objects, request)

    # filter
    data = filter_frames(data, request)

    # restrict to what the user may access (no-op unless PROJECT_ACCESS_CONTROL is on)
    if settings.PROJECT_ACCESS_CONTROL:
        data = data.filter(frame_access_q(request.user))

    # get results
    results = [frame.get_info(request.user) for frame in data[int(offset):int(offset) + int(limit)]]

    # return them
    return JsonResponse({'count': data.count(), 'results': results})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def aggregate_view(request):
    # get response
    data = Frame.objects

    # filter first, then aggregate - facet values must only reflect the accessible subset, and
    # never leak existence via counts/values beyond it (plan D8)
    data = filter_frames(data, request).all()
    if settings.PROJECT_ACCESS_CONTROL:
        data = data.filter(frame_access_q(request.user))

    # get all options
    image_types = list(data.values_list('IMAGETYP', flat=True).distinct())
    sites = list(data.values_list('SITEID', flat=True).distinct())
    telescopes = list(data.values_list('TELID', flat=True).distinct())
    instruments = list(data.values_list('INSTRUME', flat=True).distinct())
    filters = list(data.values_list('FILTER', flat=True).distinct())
    binning = list(data.values_list('XBINNING', 'YBINNING').distinct())

    # remove Nones
    filters = [(x or "None") for x in filters]

    # return all
    return JsonResponse({
        'imagetypes': sorted(image_types),
        'sites': sorted(sites),
        'telescopes': sorted(telescopes),
        'instruments': sorted(instruments),
        'filters': sorted(filters),
        'binnings': sorted(['%dx%d' % b for b in binning])
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def frame_view(request, frame_id):
    # get data
    frame, filename = _frame(request, frame_id)
    return JsonResponse(frame.get_info(request.user))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def download_view(request, frame_id):
    # get frame and filename
    frame, filename = _frame(request, frame_id)

    # send it
    with open(filename, 'rb') as fh:
        response = HttpResponse(fh.read(), content_type="image/fits")
        response.set_cookie('fileDownload', 'true', path='/')
        response['Content-Disposition'] = 'attachment; filename={}.fits.fz'.format(frame.basename)
        return response


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def related_view(request, frame_id):
    # get frame
    frame, filename = _frame(request, frame_id)

    # get all related frames, dropping any the user can't access - an accessible frame's
    # related set may still contain other projects' frames (plan D10)
    related_frames = frame.related.all()
    if settings.PROJECT_ACCESS_CONTROL:
        related_frames = filter_accessible_frames(request.user, related_frames)

    # get all related and return it
    related = [f.get_info(request.user) for f in related_frames]
    return JsonResponse(related, safe=False)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def used_in_view(request, frame_id):
    """Frames that were made from this one, e.g. the master calibrations a raw frame went into."""
    frame, filename = _frame(request, frame_id)

    # reverse of Frame.related
    frames = Frame.objects.filter(related=frame).order_by('DATE_OBS', 'id')
    if settings.PROJECT_ACCESS_CONTROL:
        frames = frames.filter(frame_access_q(request.user))

    return JsonResponse([f.get_info(request.user) for f in frames], safe=False)


@api_view(['POST'])
@permission_classes([IsAdminUser])
def validity_view(request):
    """Mark frames as valid or invalid. Takes {"ids": [...], "valid": bool, "reason": str}."""
    body = request.data if isinstance(request.data, dict) else {}
    ids, valid, reason = body.get('ids'), body.get('valid'), body.get('reason', '')

    # type() rather than isinstance(), since a bool is an int
    if not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids):
        raise ParseError('ids must be a non-empty list of frame IDs.')
    if not isinstance(valid, bool):
        raise ParseError('valid must be true or false.')
    if not isinstance(reason, str):
        raise ParseError('reason must be a string.')
    reason = reason.strip()
    if not valid and not reason:
        raise ParseError('A reason is required to mark frames invalid.')
    max_length = Frame._meta.get_field('invalid_reason').max_length
    if len(reason) > max_length:
        raise ParseError('reason must not be longer than %d characters.' % max_length)

    # without a new reason, the old one is kept when setting frames valid
    changes = {'valid': valid}
    if reason:
        changes['invalid_reason'] = reason

    ids = set(ids)
    with transaction.atomic():
        frames = Frame.objects.filter(id__in=ids)
        names = sorted(frames.select_for_update().values_list('basename', flat=True))
        if len(names) != len(ids):
            raise Http404('Unknown frame ID.')
        changed = frames.update(**changes)

    log.info('%s marked %s as %s: %s', request.user, ', '.join(names), 'valid' if valid else 'invalid', reason)
    return JsonResponse({'changed': changed})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def headers_view(request, frame_id):
    # get frame and filename
    frame, filename = _frame(request, frame_id)

    # load headers
    hdr = fits.getheader(filename, 'SCI')
    headers = [{'key': k, 'value': hdr[k]} for k in sorted(hdr.keys()) if k not in ['HISTORY', 'COMMENT', '']]

    # return them
    return JsonResponse({'results': headers})


def _render_preview(filename, size=PREVIEW_SIZE):
    """Render a small PNG preview of a frame.

    Args:
        filename: Name of FITS file.
        size: Width of preview in pixels. Frames are not enlarged beyond the default size.

    Returns:
        PNG image as bytes.
    """
    # no pyplot, it isn't thread-safe and keeps every figure alive until it is closed
    from matplotlib.figure import Figure

    # load data and trim it
    with fits.open(filename) as hdus:
        data = fitssec(hdus['SCI'], 'TRIMSEC')

    # don't enlarge small frames beyond the default size
    ny, nx = data.shape
    width = min(size, max(PREVIEW_SIZE, nx))

    # bin down to at least twice the width of the preview
    step = max(1, min(nx // (2 * width), ny))
    binned = data[:ny // step * step, :nx // step * step]
    binned = binned.reshape(ny // step, step, nx // step, step).mean(axis=(1, 3))

    # calculate cuts, from single pixels, since binning reduces the noise, and the same for all sizes
    step = max(1, min(nx // (2 * PREVIEW_SIZE), ny))
    vmin, vmax = np.nanpercentile(data[::step, ::step], [5, 95])

    # create figure, very flat frames still need a height of at least one pixel
    dpi = 100
    height = max(1, width / nx * ny)
    fig = Figure(figsize=(width / dpi, height / dpi), dpi=dpi)
    ax = fig.subplots()
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)

    # draw image
    ax.imshow(binned, vmin=vmin, vmax=vmax, cmap='Greys_r', origin='lower')

    # write to buffer and return it
    with io.BytesIO() as bio:
        fig.savefig(bio, format='png')
        return bio.getvalue()


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def preview_view(request, frame_id):
    # get frame and filename, this also checks access, so must come before answering with a 304
    frame, filename = _frame(request, frame_id)

    # get width of preview
    try:
        size = int(request.GET.get('size', default=PREVIEW_SIZE))
    except ValueError:
        raise ParseError('Invalid value for size.')
    size = max(PREVIEW_MIN_SIZE, min(size, PREVIEW_MAX_SIZE))

    # changes when the file is replaced, increase the version when previews look different
    stat = os.stat(filename)
    etag = '"v1-%d-%x-%x"' % (size, stat.st_mtime_ns, stat.st_size)

    # only render, if the browser doesn't have the current preview
    response = get_conditional_response(request, etag=etag)
    if response is None:
        response = HttpResponse(_render_preview(filename, size), content_type='image/png')

    # browsers may store it, but must ask every time
    response['ETag'] = etag
    response['Cache-Control'] = 'private, no-cache'
    return response


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def zip_view(request):
    if request.method == 'POST':
        return zip_view_post(request)
    elif request.method == 'GET':
        return zip_view_get(request)
    else:
        raise Http404


def zip_view_post(request):
    # get frames
    frames = []
    for frame_id in request.POST.getlist('frame_ids[]'):
        # a nonexistent id fails the whole request, flag on or off, exactly as before. An id
        # that exists but isn't accessible is silently skipped instead - no per-id error, so a
        # mixed selection still downloads the allowed subset (plan D9). _frame() 404s for both
        # "doesn't exist" and "exists but inaccessible" (D8), so check existence separately
        # here to tell the two apart rather than swallowing both.
        if not Frame.objects.filter(id=frame_id).exists():
            raise Http404()
        try:
            frames.append(_frame(request, frame_id))
        except Http404:
            continue

    # download
    return _download_zip(request, frames)


def zip_view_get(request):
    # get offset and limit
    try:
        offset = int(request.GET.get('offset', default=0))
        limit = int(request.GET.get('limit', default=1000))
    except ValueError:
        raise ParseError('Invalid values for offset/limit.')

    # limit to 1000
    limit = max(0, min(limit, 1000))
    offset = max(0, offset)

    # filter
    data = filter_frames(Frame.objects, request)
    if settings.PROJECT_ACCESS_CONTROL:
        data = data.filter(frame_access_q(request.user))

    # and frames
    root = settings.ARCHIVE_ROOT
    frames = [(frame, os.path.join(root, frame.path, frame.basename + '.fits.fz')) for frame in data]

    # download
    return _download_zip(request, frames)


def _download_zip(request, frames):
    # get archive root
    root = settings.ARCHIVE_ROOT

    # get name for archive
    archive_name = 'pyobsdata-' + datetime.datetime.now().strftime('%Y%m%d')

    # create zip file
    zip_file = zipstream.ZipFile()

    # add files
    for frame, filename in frames:
        # add file to zip
        if os.path.exists(filename):
            zip_file.write(filename, arcname=os.path.join(archive_name, os.path.basename(filename)))

    # create and return response
    response = StreamingHttpResponse(zip_file, content_type='application/zip')
    response.set_cookie('fileDownload', 'true', path='/')
    response['Content-Disposition'] = 'attachment; filename={}'.format(archive_name + '.zip')
    return response


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def catalog_view(request, frame_id):
    # get frame and filename
    frame, filename = _frame(request, frame_id)

    # load data and trim it
    try:
        cat = Table(fits.getdata(filename, 'CAT'))
    except KeyError:
        return HttpResponse('', content_type='text/comma-separated-values')
    except FileNotFoundError:
        raise Http404()

    # prepare response and send it
    with io.StringIO() as sio:
        # write table as CSV
        cat.write(sio, format='ascii', delimiter=',')

        # response
        return HttpResponse(sio.getvalue(), content_type='text/comma-separated-values')
