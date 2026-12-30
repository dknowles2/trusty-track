import { useRef, useState } from 'react';
import { useMutation } from 'urql';
import Modal from '../../../components/ui/Modal';
import { UPLOAD_IMAGE, BULK_ASSIGN_PHOTOS } from '../graphql/queries';
import type {
    BulkAssignPhotosMutation,
    BulkAssignPhotosMutationVariables,
    UploadImageMutation,
    UploadImageMutationVariables,
} from '../../../gql/operations';
import { useAlert } from '../../../context/AlertContext';
import { useTerminology } from '../../../context/TerminologyContext';
import { errorText } from '../../../utils/errors';
import {
    PHOTOS_REFUSED_ON_DEMO_MESSAGE,
    useIsRefusedOnDemo,
} from '../../core/hooks/useDemoRefusal';
import { RacerCombobox } from './RacerCombobox';

type UploadStatus = 'uploading' | 'done' | 'error';

interface PhotoEntry {
    localId: string;
    file: File;
    objectUrl: string;
    status: UploadStatus;
    uploadedUrl?: string;
    assignedRacerId?: number;
    photoType: 'racer' | 'car';
    /** The server's own sentence, when `status` is `'error'` (#1095) — so a
     * whole selection refused for the same reason (the demo, most often)
     * can say why once rather than N identical-looking red rows. */
    errorMessage?: string;
}

interface RacerOption {
    id: number;
    first_name: string;
    last_name: string;
    car_number?: number | null;
    racer_image_url?: string | null;
}

interface Props {
    isOpen: boolean;
    onClose: () => void;
    onSuccess: () => void;
    racers: RacerOption[];
}

// ---------- Helpers ----------

const BROWSER_SAFE_TYPES = ['image/jpeg', 'image/png', 'image/gif', 'image/webp'];

function isBrowserSafe(file: File) {
    if (BROWSER_SAFE_TYPES.includes(file.type)) return true;
    const ext = file.name.split('.').pop()?.toLowerCase();
    return ['jpg', 'jpeg', 'png', 'gif', 'webp'].includes(ext ?? '');
}

function PhotoPreview({ entry }: { entry: PhotoEntry }) {
    const [remoteLoaded, setRemoteLoaded] = useState(false);
    const isSafe = isBrowserSafe(entry.file);

    // If it's a browser-safe image, always use the local objectUrl for previewing.
    // This is instant and avoids the flicker when switching to the remote URL.
    if (isSafe) {
        return (
            <img
                src={entry.objectUrl}
                alt={entry.file.name}
                style={{
                    width: 80,
                    height: 80,
                    objectFit: 'cover',
                    borderRadius: '6px',
                    flexShrink: 0,
                    border: '1px solid var(--border-color)',
                }}
            />
        );
    }

    // For non-browser-safe images (like HEIC), we must use the converted uploadedUrl
    if (entry.uploadedUrl) {
        return (
            <div style={{ position: 'relative', width: 80, height: 80, flexShrink: 0 }}>
                {!remoteLoaded && (
                    <div style={{
                        position: 'absolute',
                        top: 0, left: 0, right: 0, bottom: 0,
                        background: 'var(--surface-soft-color)',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        justifyContent: 'center',
                        fontSize: '0.65rem',
                        color: 'var(--text-subtle-color)',
                        textAlign: 'center',
                        border: '1px solid var(--border-color)',
                        borderRadius: '6px',
                        padding: '0 4px',
                        boxSizing: 'border-box',
                        zIndex: 1,
                    }}>
                        <span style={{ fontSize: '1.2rem', marginBottom: '2px' }}>⏳</span>
                        Finalizing...
                    </div>
                )}
                <img
                    src={entry.uploadedUrl}
                    alt={entry.file.name}
                    onLoad={() => setRemoteLoaded(true)}
                    onError={() => setRemoteLoaded(true)}
                    style={{
                        width: 80,
                        height: 80,
                        objectFit: 'cover',
                        borderRadius: '6px',
                        flexShrink: 0,
                        border: '1px solid var(--border-color)',
                        display: remoteLoaded ? 'block' : 'none',
                    }}
                />
            </div>
        );
    }

    // Still uploading and not browser-safe
    return (
        <div style={{
            width: 80,
            height: 80,
            borderRadius: '6px',
            background: 'var(--surface-soft-color)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: '0.65rem',
            color: 'var(--text-subtle-color)',
            textAlign: 'center',
            border: '1px solid var(--border-color)',
            flexShrink: 0,
            padding: '0 4px',
            boxSizing: 'border-box'
        }}>
            <span style={{ fontSize: '1.2rem', marginBottom: '2px' }}>⏳</span>
            {entry.status === 'uploading' ? 'Converting...' : 'HEIC File'}
        </div>
    );
}

function readFileAsDataUrl(file: File): Promise<string> {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result as string);
        reader.onerror = reject;
        reader.readAsDataURL(file);
    });
}

// ---------- Modal ----------

export default function BulkPhotoUploadModal({ isOpen, onClose, onSuccess, racers }: Props) {
    const { showAlert } = useAlert();
    const { vehicle } = useTerminology();
    const [photos, setPhotos] = useState<PhotoEntry[]>([]);
    const fileInputRef = useRef<HTMLInputElement>(null);
    // Refused before the read, not after (#1095) — same reasoning as
    // `RacerForm`'s own photo controls, from the same server-sourced list.
    const photosRefused = useIsRefusedOnDemo('uploadImage');

    const [, uploadMutation] = useMutation<UploadImageMutation, UploadImageMutationVariables>(UPLOAD_IMAGE);
    const [, bulkAssignMutation] = useMutation<
        BulkAssignPhotosMutation,
        BulkAssignPhotosMutationVariables
    >(BULK_ASSIGN_PHOTOS);

    /** Upload one photo, sharing the request with any identical siblings.
     *
     * `inFlight` is keyed on the image's own bytes, so picking the same file
     * twice in one selection uploads it once and both entries take the answer.
     *
     * That is not only tidiness. urql keys an operation on its document plus
     * its variables, so two concurrent `uploadImage` mutations carrying an
     * identical data URL are the same key — and with the normalized cache in
     * the chain only one of them ever gets a result back. The others never
     * settled, so their photos sat on "Uploading…" forever and **Apply** stayed
     * disabled with no way out but closing the modal (#116). Issuing one
     * request per distinct image means there is nothing to collide.
     */
    const uploadEntry = async (
        entry: PhotoEntry,
        inFlight: Map<string, Promise<string>>,
    ): Promise<{ localId: string; status: UploadStatus; errorMessage?: string }> => {
        try {
            const dataUrl = await readFileAsDataUrl(entry.file);
            let pending = inFlight.get(dataUrl);
            if (!pending) {
                pending = uploadMutation({ dataUrl }).then(result => {
                    if (result.error) throw result.error;
                    if (!result.data?.uploadImage) throw new Error('Upload failed');
                    return result.data.uploadImage;
                });
                inFlight.set(dataUrl, pending);
            }
            const uploadedUrl = await pending;
            setPhotos(prev => prev.map(p =>
                p.localId === entry.localId
                    ? { ...p, status: 'done', uploadedUrl }
                    : p
            ));
            return { localId: entry.localId, status: 'done' };
        } catch (error) {
            const errorMessage = errorText(error, 'Upload failed.');
            setPhotos(prev => prev.map(p =>
                p.localId === entry.localId ? { ...p, status: 'error', errorMessage } : p
            ));
            return { localId: entry.localId, status: 'error', errorMessage };
        }
    };

    const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
        const files = Array.from(e.target.files ?? []);
        if (files.length === 0) return;
        const entries: PhotoEntry[] = files.map(f => ({
            localId: crypto.randomUUID(),
            file: f,
            objectUrl: URL.createObjectURL(f),
            status: 'uploading',
            photoType: 'racer',
        }));
        setPhotos(prev => [...prev, ...entries]);
        // Scoped to this selection: a photo picked again in a *later* selection
        // is a fresh upload, which keeps the map from growing for the life of
        // the modal and matches what the operator did.
        const inFlight = new Map<string, Promise<string>>();
        const results = await Promise.all(entries.map(entry => uploadEntry(entry, inFlight)));
        e.target.value = '';

        // Every photo in this selection refused for the identical reason —
        // the demo's own `uploadImage` refusal, almost always, since a real
        // network failure would not land the same message on every entry —
        // says so once rather than painting one red row per photo (#1095).
        // A mixed batch (some done, some genuinely failed) keeps the
        // per-row treatment below, since there is no single sentence that
        // covers it.
        const failures = results.filter(r => r.status === 'error');
        const messages = new Set(failures.map(f => f.errorMessage));
        if (failures.length > 0 && failures.length === results.length && messages.size === 1) {
            const [message] = messages;
            const failedIds = new Set(failures.map(f => f.localId));
            entries.forEach(entry => {
                if (failedIds.has(entry.localId)) URL.revokeObjectURL(entry.objectUrl);
            });
            setPhotos(prev => prev.filter(p => !failedIds.has(p.localId)));
            showAlert(message ?? 'Failed to upload photos.', 'Error');
        }
    };

    const handleRemove = (localId: string) => {
        setPhotos(prev => {
            const entry = prev.find(p => p.localId === localId);
            if (entry) URL.revokeObjectURL(entry.objectUrl);
            return prev.filter(p => p.localId !== localId);
        });
    };

    const handleClose = () => {
        photos.forEach(p => URL.revokeObjectURL(p.objectUrl));
        setPhotos([]);
        onClose();
    };

    const handleApply = async () => {
        const ready = photos.filter(p => p.status === 'done' && p.assignedRacerId && p.uploadedUrl);
        if (ready.length === 0) return;
        const result = await bulkAssignMutation({
            assignments: ready.map(p => ({
                racerId: p.assignedRacerId!,
                url: p.uploadedUrl!,
                photoType: p.photoType,
            })),
        });
        if (result.error) {
            showAlert(errorText(result.error, 'Failed to save photo assignments.'), 'Error');
            return;
        }
        const count = result.data?.bulkAssignPhotos ?? 0;
        showAlert(`${count} ${count === 1 ? 'photo' : 'photos'} assigned successfully.`, 'Success');
        onSuccess();
        handleClose();
    };

    const sortedRacers = [...racers].sort((a, b) => {
        const numA = a.car_number ?? Infinity;
        const numB = b.car_number ?? Infinity;
        if (numA !== numB) return numA - numB;
        return `${a.first_name} ${a.last_name}`.localeCompare(`${b.first_name} ${b.last_name}`);
    });

    // `RacerCombobox` (shared with the roster form and free race lane setup)
    // takes camelCase fields and a portrait, neither of which this modal's
    // own `RacerOption` carries in the shape the roster query hands it.
    const comboboxRacers = sortedRacers.map(r => ({
        id: r.id,
        firstName: r.first_name,
        lastName: r.last_name,
        carNumber: r.car_number,
        racerImageUrl: r.racer_image_url,
    }));

    const assignedCount = photos.filter(p => p.status === 'done' && p.assignedRacerId).length;
    const uploadedCount = photos.filter(p => p.status === 'done').length;
    const isAnyUploading = photos.some(p => p.status === 'uploading');

    return (
        <Modal isOpen={isOpen} onClose={handleClose} title="Upload & Assign Photos" maxWidth="820px">
            <p style={{ marginTop: 0, color: 'var(--text-strong-muted-color)', fontSize: '0.9rem' }}>
                Select one or more images. Each photo uploads immediately. Use the search box to assign each photo to a racer, then click Apply.
            </p>

            {racers.length === 0 ? (
                <p style={{ color: 'var(--text-subtle-color)', fontStyle: 'italic' }}>No racers registered yet. Add racers before uploading photos.</p>
            ) : (
                <>
                    <input
                        ref={fileInputRef}
                        type="file"
                        accept="image/*"
                        multiple
                        disabled={photosRefused}
                        style={{ display: 'none' }}
                        onChange={handleFileSelect}
                    />
                    <button
                        className="secondary-btn"
                        onClick={() => fileInputRef.current?.click()}
                        disabled={photosRefused}
                        title={photosRefused ? PHOTOS_REFUSED_ON_DEMO_MESSAGE : undefined}
                        style={{ marginBottom: '1rem', cursor: photosRefused ? 'not-allowed' : 'pointer' }}
                    >
                        Choose Photos
                    </button>
                </>
            )}

            {photos.length > 0 && (
                <div style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))',
                    gap: '12px',
                    maxHeight: '50vh',
                    overflowY: 'auto',
                    paddingRight: '4px',
                }}>
                    {photos.map(entry => (
                        <div key={entry.localId} style={{
                            display: 'flex',
                            alignItems: 'flex-start',
                            gap: '10px',
                            padding: '10px',
                            border: '1px solid var(--surface-strong-color)',
                            borderRadius: '8px',
                            background: entry.status === 'error' ? 'var(--danger-faint-bg-color)' : 'var(--surface-color)',
                        }}>
                            <PhotoPreview entry={entry} />
                            <div style={{ flex: 1, minWidth: 0 }}>
                                <div style={{ fontSize: '0.8rem', color: 'var(--text-strong-muted-color)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', marginBottom: '4px' }}>
                                    {entry.file.name}
                                </div>
                                {entry.status === 'uploading' && (
                                    <div style={{ fontSize: '0.8rem', color: 'var(--text-subtle-color)', marginBottom: '6px' }}>Uploading...</div>
                                )}
                                {entry.status === 'error' && (
                                    <div style={{ fontSize: '0.8rem', color: 'var(--danger-plain-color)', marginBottom: '6px' }}>
                                        {entry.errorMessage ?? 'Upload failed.'}{' '}
                                        <button
                                            style={{ background: 'none', border: 'none', color: 'var(--scouting-blue)', cursor: 'pointer', padding: 0, fontSize: '0.8rem', textDecoration: 'underline' }}
                                            onClick={() => {
                                                setPhotos(prev => prev.map(p =>
                                                    p.localId === entry.localId ? { ...p, status: 'uploading' } : p
                                                ));
                                                // Its own map: a retry is one
                                                // photo, with nothing to share.
                                                uploadEntry({ ...entry, status: 'uploading' }, new Map());
                                            }}
                                        >
                                            Retry
                                        </button>
                                    </div>
                                )}
                                {entry.status === 'done' && (
                                    <>
                                        <RacerCombobox
                                            racers={comboboxRacers}
                                            value={entry.assignedRacerId}
                                            onChange={racerId => setPhotos(prev => prev.map(p =>
                                                p.localId === entry.localId ? { ...p, assignedRacerId: racerId } : p
                                            ))}
                                            placeholder="— Assign to racer —"
                                            style={{ marginBottom: '6px' }}
                                        />
                                        <div style={{ display: 'flex', gap: '12px', fontSize: '0.8rem' }}>
                                            <label style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px' }}>
                                                <input
                                                    type="radio"
                                                    name={`type-${entry.localId}`}
                                                    checked={entry.photoType === 'racer'}
                                                    onChange={() => setPhotos(prev => prev.map(p =>
                                                        p.localId === entry.localId ? { ...p, photoType: 'racer' } : p
                                                    ))}
                                                />
                                                Racer photo
                                            </label>
                                            <label style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px' }}>
                                                <input
                                                    type="radio"
                                                    name={`type-${entry.localId}`}
                                                    checked={entry.photoType === 'car'}
                                                    onChange={() => setPhotos(prev => prev.map(p =>
                                                        p.localId === entry.localId ? { ...p, photoType: 'car' } : p
                                                    ))}
                                                />
                                                {vehicle} photo
                                            </label>
                                        </div>
                                    </>
                                )}
                            </div>
                            <button
                                onClick={() => handleRemove(entry.localId)}
                                title="Remove"
                                style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-faint-color)', fontSize: '1.2rem', lineHeight: 1, padding: '0 2px', flexShrink: 0 }}
                            >
                                ×
                            </button>
                        </div>
                    ))}
                </div>
            )}

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '1.5rem', paddingTop: '1rem', borderTop: '1px solid var(--divider-color)' }}>
                <span style={{ fontSize: '0.9rem', color: 'var(--text-strong-muted-color)' }}>
                    {photos.length > 0
                        ? `${assignedCount} of ${uploadedCount} uploaded ${uploadedCount === 1 ? 'photo' : 'photos'} assigned`
                        : 'No photos selected yet'}
                </span>
                <div style={{ display: 'flex', gap: '8px' }}>
                    <button className="secondary-btn" onClick={handleClose}>Cancel</button>
                    <button
                        className="secondary-btn"
                        onClick={handleApply}
                        disabled={assignedCount === 0 || isAnyUploading}
                        style={{
                            backgroundColor: assignedCount > 0 && !isAnyUploading ? 'var(--scouting-blue)' : undefined,
                            color: assignedCount > 0 && !isAnyUploading ? 'var(--on-primary-color)' : undefined,
                            opacity: assignedCount === 0 || isAnyUploading ? 0.5 : 1,
                        }}
                    >
                        {assignedCount > 0
                            ? `Apply ${assignedCount} ${assignedCount === 1 ? 'Assignment' : 'Assignments'}`
                            : 'Apply'}
                    </button>
                </div>
            </div>
        </Modal>
    );
}
