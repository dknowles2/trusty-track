import React, { createContext, useContext, useState, useRef, useEffect, useCallback } from 'react';
import { withPin } from '../api/pin';
import { errorText } from '../utils/errors';

type ConnectionStatus = 'disconnected' | 'connecting' | 'connected' | 'error';

interface SerialProxyContextType {
    status: ConnectionStatus;
    errorMsg: string | null;
    activeTrackId: number | null;
    connect: (trackId: number) => Promise<void>;
    disconnect: () => Promise<void>;
    isSupported: boolean;
}

const SerialProxyContext = createContext<SerialProxyContextType | undefined>(undefined);

interface SerialReader {
    read: () => Promise<{ value: Uint8Array, done: boolean }>;
    releaseLock: () => void;
    // Needed to reopen the port: close() rejects while a reader holds the lock,
    // and a reader only lets go once its stream ends.
    cancel: () => Promise<void>;
}

interface SerialWriter {
    write: (data: Uint8Array) => Promise<void>;
    releaseLock: () => void;
}

interface SerialPort {
    readable: { getReader: () => SerialReader };
    writable: { getWriter: () => SerialWriter };
    open: (options: {
        baudRate: number;
        dataBits?: number;
        stopBits?: number;
        parity?: 'none' | 'even' | 'odd';
    }) => Promise<void>;
    close: () => Promise<void>;
}

interface SerialApi {
    getPorts?: () => Promise<SerialPort[]>;
    requestPort: () => Promise<SerialPort>;
}


/**
 * The port framing the backend asked for.
 *
 * The backend describes a device in pyserial's terms, because that is what the
 * backend-direct path opens the port with. Web Serial spells the same three
 * settings differently, so the translation happens here rather than the server
 * carrying two vocabularies for one device.
 */
const PARITY: Record<string, 'none' | 'even' | 'odd'> = {
    N: 'none',
    E: 'even',
    O: 'odd',
};

interface ConfigureMessage {
    baud_rate: number;
    data_bits?: number;
    stop_bits?: number;
    parity?: string;
}

const portOptions = (msg: ConfigureMessage) => ({
    baudRate: msg.baud_rate,
    // Web Serial defaults to 8-N-1, which is also what these fall back to. An
    // older backend that sends only the baud rate therefore behaves as before.
    dataBits: msg.data_bits ?? 8,
    stopBits: msg.stop_bits ?? 1,
    parity: PARITY[msg.parity ?? 'N'] ?? 'none',
});

const RECOVERABLE_SERIAL_ERRORS = new Set([
    'BreakError',
    'FramingError',
    'ParityError',
    'BufferOverrunError',
]);

export const SerialProxyProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
    const [status, setStatus] = useState<ConnectionStatus>('disconnected');
    const [errorMsg, setErrorMsg] = useState<string | null>(null);
    const [activeTrackId, setActiveTrackId] = useState<number | null>(null);

    // Using any for Web Serial API as it might not be in the default TS lib
    // but defining a minimal interface would be better if we had one.
    const portRef = useRef<SerialPort | null>(null);
    const wsRef = useRef<WebSocket | null>(null);
    // The read loop, and the handle needed to stop it. Reopening the port means
    // ending the loop first, and the loop has to be able to tell that ending
    // from a device being unplugged — one reopens, the other hangs up.
    const readerRef = useRef<SerialReader | null>(null);
    const readLoopRef = useRef<Promise<void> | null>(null);
    const readingRef = useRef(false);
    // Serialized ws.onmessage queue, in-flight teardown promise, and per-connection
    // state so teardown awaits in-flight port.open() / writer.write() / port.close()
    // before a new connect() reopens the port, and stale handlers cannot clobber
    // a newer connection or local error.
    const messageQueueRef = useRef<Promise<void>>(Promise.resolve());
    const teardownPromiseRef = useRef<Promise<void>>(Promise.resolve());
    const connClosedRef = useRef<{ closed: boolean; hasError: boolean }>({ closed: true, hasError: false });
    const unmountedRef = useRef(false);

    const isSupported = typeof navigator !== 'undefined' && 'serial' in navigator;

    const startReading = useCallback(async (port: SerialPort, ws: WebSocket) => {
        readingRef.current = true;
        readLoop: while (readingRef.current && port.readable && ws.readyState === WebSocket.OPEN) {
            let reader: SerialReader | null = null;
            try {
                reader = port.readable.getReader();
                readerRef.current = reader;
                while (true) {
                    const { value, done } = await reader.read();
                    if (done) break readLoop;
                    if (!value || ws.readyState !== WebSocket.OPEN) break readLoop;
                    const decoded = new TextDecoder().decode(value);
                    console.log('Serial PROXY RX:', decoded.replace(/\r/g, '\\r').replace(/\n/g, '\\n'));
                    let binary = '';
                    for (let i = 0; i < value.length; i += 8192) {
                        binary += String.fromCharCode(...value.subarray(i, i + 8192));
                    }
                    ws.send(JSON.stringify({
                        type: 'serial_rx',
                        data: btoa(binary)
                    }));
                }
            } catch (err: unknown) {
                const name = err instanceof Error ? err.name : (err as { name?: string })?.name;
                if (
                    name
                    && RECOVERABLE_SERIAL_ERRORS.has(name)
                    && readingRef.current
                    && port.readable
                    && ws.readyState === WebSocket.OPEN
                ) {
                    console.warn(`Recoverable serial read error (${name}), resuming read loop`);
                    continue;
                }
                console.error('Serial read error:', err);
                break;
            } finally {
                if (reader) {
                    try {
                        reader.releaseLock();
                    } catch {
                        // Reader lock already released or stream errored.
                    }
                }
                if (readerRef.current === reader) {
                    readerRef.current = null;
                }
            }
        }
        // Device was unplugged or read loop ended — close the WebSocket so the
        // backend transitions to DISCONNECTED and ws.onclose updates our status.
        // Not when we stopped the loop ourselves: the port is about to be
        // reopened with different framing and the connection outlives it.
        if (readingRef.current && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
            console.log('Serial device disconnected, closing WebSocket');
            ws.close();
        }
    }, []);

    const stopReading = useCallback(async () => {
        readingRef.current = false;
        try {
            await readerRef.current?.cancel();
        } catch {
            // A reader on a port that has already gone. Nothing to release.
        }
        try {
            await readLoopRef.current;
        } catch {
            // The loop's own errors are logged where they happen.
        }
        readLoopRef.current = null;
    }, []);

    const disconnect = useCallback(async () => {
        // Mark and rotate the active connection token first so any pending
        // connect() (awaiting teardown/getPorts/requestPort), queued ws.onmessage,
        // or in-flight ws.onclose immediately yields; then await any prior
        // teardown, messageQueue, and stopReading() before closing the port.
        const teardownToken = { closed: true, hasError: false };
        connClosedRef.current.closed = true;
        connClosedRef.current = teardownToken;
        if (wsRef.current) {
            wsRef.current.onclose = null;
            wsRef.current.onerror = null;
            wsRef.current.close();
        }
        wsRef.current = null;
        const prevTeardown = teardownPromiseRef.current;
        const teardown = (async () => {
            await prevTeardown.catch(() => {});
            await messageQueueRef.current.catch(() => {});
            await stopReading();
            try {
                await portRef.current?.close();
            } catch {
                // Already gone, or never got past requestPort().
            }
            portRef.current = null;
        })();
        teardownPromiseRef.current = teardown;
        await teardown;
        if (connClosedRef.current === teardownToken && !unmountedRef.current) {
            setStatus('disconnected');
            setActiveTrackId(null);
        }
    }, [stopReading]);

    const connect = useCallback(async (trackId: number) => {
        if (!isSupported) return;

        // If already connected to the same track, do nothing
        if (status === 'connected' && activeTrackId === trackId && !connClosedRef.current.closed) return;

        // Claim a fresh per-connection token BEFORE awaiting any prior teardown,
        // getPorts(), or requestPort() so a concurrent disconnect(), unmount, or
        // second connect() immediately supersedes this attempt and no superseded
        // disconnect() can clobber our React state.
        connClosedRef.current.closed = true;
        const connState = { closed: false, hasError: false };
        connClosedRef.current = connState;

        if (wsRef.current) {
            wsRef.current.onclose = null;
            wsRef.current.onerror = null;
            wsRef.current.close();
            wsRef.current = null;
        }
        const prevTeardown = teardownPromiseRef.current;
        const teardown = (async () => {
            await prevTeardown.catch(() => {});
            await messageQueueRef.current.catch(() => {});
            await stopReading();
            try {
                await portRef.current?.close();
            } catch {
                // Already gone, or never got past requestPort().
            }
            portRef.current = null;
        })();
        teardownPromiseRef.current = teardown;
        await teardown;
        if (connClosedRef.current !== connState || unmountedRef.current) return;

        try {
            setStatus('connecting');
            setErrorMsg(null);
            setActiveTrackId(trackId);

            // 1. Obtain port: reuse previously granted port if exactly one
            // exists (promptless reconnect for returning operators and kiosk setups),
            // otherwise prompt the user to select one.
            const serial = (navigator as unknown as { serial: SerialApi }).serial;
            const existingPorts = typeof serial.getPorts === 'function' ? await serial.getPorts() : [];
            if (connClosedRef.current !== connState || unmountedRef.current) return;
            const port = existingPorts.length === 1
                ? existingPorts[0]
                : await serial.requestPort();
            if (connClosedRef.current !== connState || unmountedRef.current) return;

            // 2. Open WebSocket
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            // Operator-only when a PIN is set (#15). This socket is the timer:
            // what it reports becomes the result of a heat.
            const wsUrl = withPin(`${protocol}//${window.location.host}/ws/timer/${trackId}`);
            const ws = new WebSocket(wsUrl);
            wsRef.current = ws;

            ws.onopen = () => {
                console.log('Handshake: Proxy WebSocket opened');
            };

            // Serialize ws.onmessage handling through a promise chain stored in
            // `messageQueueRef` so back-to-back `serial_tx` bursts never race
            // on `port.writable.getWriter()` and teardown awaits in-flight ops.
            messageQueueRef.current = Promise.resolve();

            const isLive = () =>
                !connState.closed
                && wsRef.current === ws
                && ws.readyState === WebSocket.OPEN;

            ws.onmessage = (event) => {
                messageQueueRef.current = messageQueueRef.current
                    .then(async () => {
                        if (!isLive()) return;
                        console.log('Handshake: Received message:', event.data);
                        const msg = JSON.parse(event.data);
                        if (msg.type === 'configure') {
                            try {
                                const options = portOptions(msg);
                                console.log('Handshake: Configuring port:', options);
                                if (portRef.current) {
                                    console.log('Handshake: Reopening port with new framing');
                                    await stopReading();
                                    await portRef.current.close();
                                    portRef.current = null;
                                }
                                if (!isLive()) return;
                                await port.open(options);
                                if (!isLive()) {
                                    try {
                                        await port.close();
                                    } catch {
                                        // Best-effort close on teardown during open.
                                    }
                                    return;
                                }
                                portRef.current = port;
                                console.log('Handshake: Port opened successfully, sending ready');
                                ws.send(JSON.stringify({ type: 'ready' }));
                                setStatus('connected');
                                readLoopRef.current = startReading(port, ws);
                            } catch (err: unknown) {
                                if (!isLive()) return;
                                connState.hasError = true;
                                setErrorMsg(
                                    errorText(err, 'Could not connect to the USB timer. Unplug the timer, plug it back in, and try again.'),
                                );
                                setStatus('error');
                                ws.close();
                            }
                        } else if (msg.type === 'serial_tx') {
                            if (!port.writable) {
                                connState.hasError = true;
                                setErrorMsg('Lost connection to the USB timer. Check the USB cable.');
                                setStatus('error');
                                ws.close();
                                return;
                            }
                            let writer: SerialWriter | null = null;
                            try {
                                writer = port.writable.getWriter();
                                const data = Uint8Array.from(atob(msg.data), (c) => c.charCodeAt(0));
                                const decodedTx = new TextDecoder().decode(data);
                                console.log('Serial PROXY TX:', decodedTx.replace(/\r/g, '\\r').replace(/\n/g, '\\n'));
                                await writer.write(data);
                            } catch (err: unknown) {
                                if (isLive()) {
                                    connState.hasError = true;
                                    setErrorMsg(
                                        errorText(err, 'Could not send a command to the USB timer. Check the USB cable.'),
                                    );
                                    setStatus('error');
                                    ws.close();
                                }
                            } finally {
                                if (writer) {
                                    try {
                                        writer.releaseLock();
                                    } catch {
                                        // Already released or stream errored.
                                    }
                                }
                            }
                        }
                    })
                    .catch((err: unknown) => {
                        console.error('Handshake: Unexpected message handler error:', err);
                        if (isLive()) {
                            connState.hasError = true;
                            setErrorMsg(errorText(err, 'Unexpected USB timer connection error.'));
                            setStatus('error');
                            ws.close();
                        }
                    });
                return messageQueueRef.current;
            };

            ws.onclose = async (event: CloseEvent) => {
                if (connClosedRef.current !== connState) return;
                connState.closed = true;
                if (wsRef.current === ws) {
                    wsRef.current = null;
                }
                // Wait for any in-flight configure / serial_tx to release locks
                // before stopping the reader and closing the port. Record the
                // teardown promise so a quick reconnect awaits port.close().
                const teardown = (async () => {
                    await messageQueueRef.current.catch(() => {});
                    await stopReading();
                    try {
                        await portRef.current?.close();
                    } catch {
                        // The device is already gone; nothing left to release.
                    }
                    portRef.current = null;
                })();
                teardownPromiseRef.current = teardown;
                await teardown;
                if (connClosedRef.current !== connState || unmountedRef.current) return;
                // The server closes this socket with a reason for the role
                // check, a track problem, or a second connection taking the
                // timer over (#301) — surfaced here rather than discarded, so
                // a demoted or refused tab says so instead of just reading
                // "disconnected". A reason-less close is the device going away,
                // or this tab's own WebSocket.close() outside disconnect()
                // (which detaches this handler before it closes the socket).
                // Keep `activeTrackId` on error so the error stays scoped to
                // the track that failed rather than bleeding onto other tracks.
                if (event.reason) {
                    setErrorMsg(event.reason);
                    setStatus('error');
                } else if (!connState.hasError) {
                    setActiveTrackId(null);
                    setStatus('disconnected');
                }
            };

            ws.onerror = () => {
                if (connClosedRef.current !== connState || unmountedRef.current) return;
                connState.hasError = true;
                setErrorMsg('Could not connect to Trusty Track. Check your network connection and try again.');
                setStatus('error');
            };

        } catch (err: unknown) {
            if (connClosedRef.current !== connState || unmountedRef.current) return;
            const e = err as { name?: string };
            if (e.name === 'NotFoundError') {
                connState.closed = true;
                setStatus('disconnected');
                setActiveTrackId(null);
            } else {
                connState.closed = true;
                connState.hasError = true;
                setErrorMsg(errorText(err, 'The timer connection failed.'));
                setStatus('error');
            }
        }
    }, [isSupported, status, activeTrackId, startReading, stopReading]);

    // Clean up on app unmount. Same ordering as disconnect() and onclose, for
    // the same reason — close() rejects while a reader holds the lock. React
    // cannot await a cleanup function, so this fires the teardown and does not
    // wait on it; the provider is unmounting for good, so nothing here reads
    // the result.
    useEffect(() => {
        unmountedRef.current = false;
        return () => {
            unmountedRef.current = true;
            connClosedRef.current.closed = true;
            connClosedRef.current = { closed: true, hasError: false };
            readingRef.current = false;
            if (wsRef.current) {
                wsRef.current.onclose = null;
                wsRef.current.onerror = null;
                wsRef.current.close();
            }
            wsRef.current = null;
            const prevTeardown = teardownPromiseRef.current;
            void (async () => {
                await prevTeardown.catch(() => {});
                await messageQueueRef.current.catch(() => {});
                await stopReading();
                try {
                    await portRef.current?.close();
                } catch {
                    // Already gone.
                }
                portRef.current = null;
            })();
        };
    }, [stopReading]);

    return (
        <SerialProxyContext.Provider value={{ status, errorMsg, activeTrackId, connect, disconnect, isSupported }}>
            {children}
        </SerialProxyContext.Provider>
    );
};

// eslint-disable-next-line react-refresh/only-export-components
export const useSerialProxy = () => {
    const context = useContext(SerialProxyContext);
    if (context === undefined) {
        throw new Error('useSerialProxy must be used within a SerialProxyProvider');
    }
    return context;
};
